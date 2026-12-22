from django.contrib.auth import authenticate, login, logout
from django.conf import settings
from django.db import transaction
from django.db.models import Q, Sum
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.views.decorators.http import require_GET
from django.utils.decorators import method_decorator
from rest_framework import generics, serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Agent, AuditEvent, Conversation, Execution, Message, Project, Task
from .serializers import AgentSerializer, AuditEventSerializer, ConversationSerializer, ExecutionSerializer, MessageSerializer, ProjectSerializer, TaskSerializer
from .services import audit, cancel_execution, enqueue
from . import cli_runtime


@ensure_csrf_cookie
@require_GET
def csrf(request):
    return JsonResponse({"csrfToken": get_token(request)})


def csrf_failure(request, reason=""):
    return JsonResponse({"detail": "Validación CSRF rechazada. Actualiza la sesión y vuelve a intentarlo."}, status=403)


def identity(user):
    return {"id": str(user.pk), "username": user.username}


class Me(APIView):
    def get(self, request):
        return Response(identity(request.user))


@method_decorator(csrf_protect, name="dispatch")
class Login(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "login"

    def post(self, request):
        username = request.data.get("username", "")
        password = request.data.get("password", "")
        if not isinstance(username, str) or not isinstance(password, str) or len(username) > 150 or len(password) > 1024:
            return Response({"detail": "Credenciales no válidas."}, status=400)
        user = authenticate(request, username=username, password=password)
        if user is None:
            return Response({"detail": "Usuario o contraseña incorrectos."}, status=403)
        login(request, user)
        audit(user, "auth.login", "Sesión iniciada.")
        return Response(identity(user))


class Logout(APIView):
    def post(self, request):
        audit(request.user, "auth.logout", "Sesión cerrada.")
        logout(request)
        return Response({"detail": "Sesión cerrada."})


class OwnedQueryset:
    def get_queryset(self):
        queryset = self.queryset.filter(owner=self.request.user)
        project = self.request.query_params.get("project")
        if project and self.queryset.model in (Task, Conversation):
            try:
                serializers.UUIDField().run_validation(project)
            except serializers.ValidationError:
                raise serializers.ValidationError("Proyecto no válido.")
            queryset = queryset.filter(project_id=project)
        agent = self.request.query_params.get("agent")
        if agent and self.queryset.model is Conversation:
            serializers.UUIDField().run_validation(agent)
            queryset = queryset.filter(agent_id=agent)
        return queryset

    def perform_create(self, serializer):
        instance = serializer.save(owner=self.request.user)
        audit(self.request.user, instance._meta.model_name + ".created", f"Se creó {getattr(instance, 'name', getattr(instance, 'title', 'una conversación'))}.")


class Projects(OwnedQueryset, generics.ListCreateAPIView):
    queryset = Project.objects.order_by("-created_at")
    serializer_class = ProjectSerializer


class ProjectDetail(OwnedQueryset, generics.RetrieveUpdateAPIView):
    queryset = Project.objects.all()
    serializer_class = ProjectSerializer
    http_method_names = ["get", "patch", "head", "options"]

    @transaction.atomic
    def patch(self, request, *args, **kwargs):
        self.queryset = self.queryset.select_for_update()
        response = super().patch(request, *args, **kwargs)
        audit(request.user, "project.updated", "Proyecto actualizado.")
        return response


class Agents(OwnedQueryset, generics.ListAPIView):
    queryset = Agent.objects.order_by("created_at")
    serializer_class = AgentSerializer


class AgentDetail(OwnedQueryset, generics.UpdateAPIView):
    queryset = Agent.objects.all()
    serializer_class = AgentSerializer
    http_method_names = ["patch", "options"]

    def perform_update(self, serializer):
        serializer.save()
        audit(self.request.user, "agent.updated", "Configuración de consulta del agente actualizada. No dispone de herramientas ejecutables.")


class Tasks(OwnedQueryset, generics.ListCreateAPIView):
    queryset = Task.objects.order_by("priority", "-created_at")
    serializer_class = TaskSerializer


class TaskDetail(OwnedQueryset, generics.UpdateAPIView):
    queryset = Task.objects.all()
    serializer_class = TaskSerializer
    http_method_names = ["patch", "options"]

    @transaction.atomic
    def patch(self, request, *args, **kwargs):
        self.queryset = self.queryset.select_for_update()
        response = super().patch(request, *args, **kwargs)
        audit(request.user, "task.updated", f"Tarea actualizada a {response.data['status']}.")
        return response


class Conversations(OwnedQueryset, generics.ListCreateAPIView):
    queryset = Conversation.objects.order_by("-created_at")
    serializer_class = ConversationSerializer


class SendMessageSerializer(serializers.Serializer):
    content = serializers.CharField(max_length=12000, trim_whitespace=True)


class Messages(APIView):
    throttle_scope = "enqueue"

    def get_conversation(self, request, pk):
        return get_object_or_404(Conversation, pk=pk, owner=request.user)

    def get(self, request, pk):
        conversation = self.get_conversation(request, pk)
        return Response(MessageSerializer(conversation.messages.all()[:1000], many=True).data)

    def post(self, request, pk):
        conversation = self.get_conversation(request, pk)
        serializer = SendMessageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        message, execution = enqueue(conversation, serializer.validated_data["content"])
        return Response({"message": MessageSerializer(message).data, "execution": ExecutionSerializer(execution).data}, status=202)


class Executions(OwnedQueryset, generics.ListAPIView):
    queryset = Execution.objects.order_by("-created_at")
    serializer_class = ExecutionSerializer

    def get_queryset(self):
        return super().get_queryset()[:200]


class Cancel(APIView):
    def post(self, request, pk):
        execution = get_object_or_404(Execution, pk=pk, owner=request.user)
        return Response(ExecutionSerializer(cancel_execution(execution)).data)


class Activity(OwnedQueryset, generics.ListAPIView):
    queryset = AuditEvent.objects.all()
    serializer_class = AuditEventSerializer

    def get_queryset(self):
        return super().get_queryset()[:200]


class Dashboard(APIView):
    def get(self, request):
        tasks = Task.objects.filter(owner=request.user)
        executions = Execution.objects.filter(owner=request.user)
        usage = executions.aggregate(input=Sum("input_tokens"), output=Sum("output_tokens"))
        running = Agent.objects.filter(owner=request.user).filter(Q(executions__status="RUNNING") | Q(tasks__status="RUNNING")).distinct().count()
        return Response({"projects_active": Project.objects.filter(owner=request.user, status="ACTIVE").count(), "tasks_completed": tasks.filter(status="COMPLETED").count(), "tasks_pending": tasks.exclude(status__in=["COMPLETED", "CANCELLED", "FAILED"]).count(), "agents_running": running, "blocked": tasks.filter(status__in=["BLOCKED", "WAITING_APPROVAL"]).count(), "tokens_used": (usage["input"] or 0) + (usage["output"] or 0), "cost_usd": None, "activity": AuditEventSerializer(AuditEvent.objects.filter(owner=request.user)[:20], many=True).data})


class Integrations(APIView):
    def get(self, request):
        configured = bool(settings.LLM_ALLOW_API and settings.LLM_API_KEY and settings.LLM_MODEL)
        return Response([
            {"id": "llm", "name": "Proveedor API", "connected": configured, "detail": "Modo API permitido, credencial y modelo configurados; conexión no verificada. Facturación independiente." if configured else "API desactivada o sin configurar. Requiere autorización explícita mediante LLM_ALLOW_API=true."},
            {"id": "github", "name": "GitHub", "connected": False, "detail": "Integración pendiente; sin acceso a repositorios."},
            {"id": "email", "name": "Correo", "connected": False, "detail": "Integración pendiente; no se envían mensajes."},
            {"id": "calendar", "name": "Calendario", "connected": False, "detail": "Integración pendiente; sin acceso a eventos."},
        ] + [{**engine, "connected": engine["available"]} for engine in cli_runtime.list_engines()])


class Engines(APIView):
    def get(self, request):
        return Response({"default_engine": settings.LLM_ENGINE, "api_allowed": settings.LLM_ALLOW_API, "engines": cli_runtime.list_engines(refresh=request.query_params.get("refresh") == "1")})
