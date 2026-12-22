from django.urls import path
from . import views

urlpatterns = [
    path("auth/csrf/", views.csrf), path("auth/me/", views.Me.as_view()),
    path("auth/login/", views.Login.as_view()), path("auth/logout/", views.Logout.as_view()),
    path("dashboard/", views.Dashboard.as_view()),
    path("engines/", views.Engines.as_view()),
    path("projects/", views.Projects.as_view()), path("projects/<uuid:pk>/", views.ProjectDetail.as_view()),
    path("agents/", views.Agents.as_view()), path("agents/<uuid:pk>/", views.AgentDetail.as_view()),
    path("tasks/", views.Tasks.as_view()), path("tasks/<uuid:pk>/", views.TaskDetail.as_view()),
    path("conversations/", views.Conversations.as_view()), path("conversations/<uuid:pk>/messages/", views.Messages.as_view()),
    path("executions/", views.Executions.as_view()), path("executions/<uuid:pk>/cancel/", views.Cancel.as_view()),
    path("activity/", views.Activity.as_view()), path("integrations/", views.Integrations.as_view()),
]
