import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Owned(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class Project(Owned):
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True, max_length=10000)
    status = models.CharField(max_length=12, choices=[("ACTIVE", "ACTIVE"), ("ARCHIVED", "ARCHIVED")], default="ACTIVE")
    budget_tokens = models.PositiveIntegerField(default=50000, validators=[MinValueValidator(1), MaxValueValidator(10000000)])
    charged_tokens = models.PositiveIntegerField(default=0)
    reserved_tokens = models.PositiveIntegerField(default=0)


class Agent(Owned):
    class Engine(models.TextChoices):
        DEFAULT = "default", "Predeterminado"
        CODEX = "codex", "Codex"
        CLAUDE = "claude", "Claude Code"
        OPENCODE = "opencode", "OpenCode"
        API = "api", "API"

    name = models.CharField(max_length=80)
    role = models.CharField(max_length=120)
    department = models.CharField(max_length=80)
    personality = models.TextField(blank=True, max_length=2000)
    initials = models.CharField(max_length=3, default="AI")
    color = models.CharField(max_length=20, default="#22c55e")
    autonomy = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(1)])
    model = models.CharField(max_length=100, default="", blank=True)
    engine = models.CharField(max_length=12, choices=Engine.choices, default=Engine.DEFAULT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner", "name"], name="unique_staff_per_owner")]


class Task(Owned):
    class Status(models.TextChoices):
        PENDING = "PENDING"
        READY = "READY"
        RUNNING = "RUNNING"
        REVIEW = "REVIEW"
        COMPLETED = "COMPLETED"
        BLOCKED = "BLOCKED"
        FAILED = "FAILED"
        CANCELLED = "CANCELLED"
        WAITING_APPROVAL = "WAITING_APPROVAL"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="tasks")
    agent = models.ForeignKey(Agent, on_delete=models.PROTECT, related_name="tasks")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, max_length=10000)
    priority = models.PositiveSmallIntegerField(default=2, validators=[MinValueValidator(1), MaxValueValidator(3)])
    budget_tokens = models.PositiveIntegerField(default=4000, validators=[MinValueValidator(1), MaxValueValidator(10000000)])
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    acceptance_criteria = models.TextField(max_length=10000)
    evidence = models.TextField(blank=True, max_length=20000)
    dependencies = models.ManyToManyField("self", symmetrical=False, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class Conversation(Owned):
    agent = models.ForeignKey(Agent, on_delete=models.PROTECT, related_name="conversations")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, null=True, blank=True)
    charged_tokens = models.PositiveIntegerField(default=0)
    reserved_tokens = models.PositiveIntegerField(default=0)


class Execution(Owned):
    class Status(models.TextChoices):
        PENDING = "PENDING"
        RUNNING = "RUNNING"
        COMPLETED = "COMPLETED"
        FAILED = "FAILED"
        CANCELLED = "CANCELLED"

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="executions")
    agent = models.ForeignKey(Agent, on_delete=models.PROTECT, related_name="executions")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    error = models.TextField(blank=True)
    input_tokens = models.PositiveIntegerField(null=True, blank=True)
    output_tokens = models.PositiveIntegerField(null=True, blank=True)
    reserved_tokens = models.PositiveIntegerField(default=0)
    max_output_tokens = models.PositiveIntegerField(default=1)
    accounted = models.BooleanField(default=False)
    model = models.CharField(max_length=100, blank=True)
    engine = models.CharField(max_length=12, choices=[(value, label) for value, label in Agent.Engine.choices if value != "default"], default="api", editable=False)
    prompt = models.JSONField(default=list)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["conversation"], condition=models.Q(status__in=["PENDING", "RUNNING"]), name="one_active_execution_per_conversation")]


class Message(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=12, choices=[("user", "user"), ("assistant", "assistant"), ("system", "system")])
    content = models.TextField(max_length=40000)
    created_at = models.DateTimeField(auto_now_add=True)
    execution = models.ForeignKey(Execution, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]


class AuditEvent(Owned):
    action = models.CharField(max_length=80)
    detail = models.TextField(max_length=1000)

    class Meta:
        ordering = ["-created_at"]
