from django.conf import settings
from django.db.models import Case, IntegerField, Value, When
from rest_framework import serializers

from .models import Agent, AuditEvent, Conversation, Execution, Message, Project, Task


class ProjectSerializer(serializers.ModelSerializer):
    class Meta:
        model = Project
        fields = ["id", "name", "description", "status", "budget_tokens", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_budget_tokens(self, value):
        if self.instance and value < self.instance.charged_tokens + self.instance.reserved_tokens:
            raise serializers.ValidationError("El presupuesto no puede ser menor al consumo y las reservas existentes.")
        return value


class AgentSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()
    current_task = serializers.SerializerMethodField()
    project = serializers.SerializerMethodField()
    last_result = serializers.SerializerMethodField()
    execution_started_at = serializers.SerializerMethodField()
    model = serializers.CharField(max_length=100, required=False, allow_blank=True)

    class Meta:
        model = Agent
        fields = ["id", "name", "role", "department", "personality", "initials", "color", "status", "autonomy", "engine", "model", "current_task", "project", "last_result", "execution_started_at"]
        read_only_fields = ["id", "name", "role", "department", "personality", "initials", "color"]

    def active(self, obj):
        cache = self.context.setdefault("active_cache", {})
        if obj.id not in cache:
            cache[obj.id] = obj.executions.filter(status__in=["PENDING", "RUNNING"]).order_by("created_at").first()
        return cache[obj.id]

    def get_status(self, obj):
        active = self.active(obj)
        if active:
            return "RUNNING" if active.status == "RUNNING" else "QUEUED"
        task = self.selected_task(obj)
        if task:
            return task.status
        latest = obj.executions.order_by("-created_at").first()
        return "ERROR" if latest and latest.status == "FAILED" else "IDLE"

    def selected_task(self, obj):
        cache = self.context.setdefault("task_cache", {})
        if obj.id not in cache:
            statuses = ["RUNNING", "REVIEW", "WAITING_APPROVAL", "BLOCKED"]
            rank = Case(*[When(status=status, then=Value(index)) for index, status in enumerate(statuses)], output_field=IntegerField())
            cache[obj.id] = obj.tasks.filter(status__in=statuses).annotate(rank=rank).order_by("rank", "priority", "created_at", "id").first()
        return cache[obj.id]

    def get_current_task(self, obj):
        task = self.selected_task(obj)
        return str(task.id) if task else None

    def get_project(self, obj):
        active = self.active(obj)
        if active:
            return str(active.conversation.project_id) if active.conversation.project_id else None
        task = self.selected_task(obj)
        return str(task.project_id) if task else None

    def get_last_result(self, obj):
        message = Message.objects.filter(conversation__agent=obj, role="assistant").order_by("-created_at").first()
        return message.content[:500] if message else None

    def get_execution_started_at(self, obj):
        active = self.active(obj)
        return active.started_at.isoformat() if active and active.started_at else None

    def to_representation(self, obj):
        data = super().to_representation(obj)
        engine = settings.LLM_ENGINE if obj.engine == "default" else obj.engine
        data["model"] = obj.model or (settings.LLM_MODEL if engine == "api" else settings.OPENCODE_MODEL if engine == "opencode" else "")
        return data


TRANSITIONS = {
    "PENDING": {"READY", "BLOCKED", "CANCELLED", "WAITING_APPROVAL"},
    "READY": {"RUNNING", "BLOCKED", "CANCELLED", "WAITING_APPROVAL"},
    "RUNNING": {"REVIEW", "BLOCKED", "FAILED", "CANCELLED", "WAITING_APPROVAL"},
    "REVIEW": {"COMPLETED", "RUNNING", "BLOCKED", "WAITING_APPROVAL"},
    "BLOCKED": {"READY", "CANCELLED"},
    "WAITING_APPROVAL": {"READY", "CANCELLED"},
    "FAILED": {"READY", "CANCELLED"},
    "COMPLETED": set(),
    "CANCELLED": set(),
}


class TaskSerializer(serializers.ModelSerializer):
    class Meta:
        model = Task
        fields = ["id", "project", "agent", "title", "description", "priority", "budget_tokens", "status", "acceptance_criteria", "evidence", "dependencies", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user = self.context["request"].user
        self.fields["project"].queryset = Project.objects.filter(owner=user)
        self.fields["agent"].queryset = Agent.objects.filter(owner=user)
        self.fields["dependencies"].child_relation.queryset = Task.objects.filter(owner=user)

    def validate(self, attrs):
        if self.instance:
            if set(self.initial_data) - {"status", "evidence"}:
                raise serializers.ValidationError("Solo se permite cambiar estado y evidencia.")
            status = attrs.get("status", self.instance.status)
            if status != self.instance.status and status not in TRANSITIONS[self.instance.status]:
                raise serializers.ValidationError("Transición de estado no permitida.")
            if status in {"READY", "RUNNING", "REVIEW", "COMPLETED"} and self.instance.dependencies.exclude(status="COMPLETED").exists():
                raise serializers.ValidationError("Hay dependencias pendientes de completar.")
            if status == "COMPLETED" and not attrs.get("evidence", self.instance.evidence).strip():
                raise serializers.ValidationError("Completar una tarea requiere evidencia verificable.")
        else:
            if attrs.get("status", "PENDING") != "PENDING" or attrs.get("evidence"):
                raise serializers.ValidationError("Las tareas nuevas deben iniciar en PENDING y sin evidencia.")
            project = attrs.get("project")
            if project and project.status != "ACTIVE":
                raise serializers.ValidationError("El proyecto está archivado.")
            for dependency in attrs.get("dependencies", []):
                if dependency.project_id != project.id:
                    raise serializers.ValidationError("Las dependencias deben pertenecer al mismo proyecto.")
            if project and attrs.get("budget_tokens", 4000) > project.budget_tokens:
                raise serializers.ValidationError("El presupuesto de tarea supera el presupuesto del proyecto.")
        return attrs


class ConversationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Conversation
        fields = ["id", "agent", "project", "created_at"]
        read_only_fields = ["id", "created_at"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user = self.context["request"].user
        self.fields["agent"].queryset = Agent.objects.filter(owner=user)
        self.fields["project"].queryset = Project.objects.filter(owner=user, status="ACTIVE")


class MessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Message
        fields = ["id", "role", "content", "created_at", "execution"]


class ExecutionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Execution
        fields = ["id", "agent", "conversation", "engine", "model", "status", "error", "input_tokens", "output_tokens", "created_at", "started_at", "finished_at"]


class AuditEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditEvent
        fields = ["id", "action", "detail", "created_at"]
