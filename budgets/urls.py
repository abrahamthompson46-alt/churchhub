from django.urls import path

from . import views

app_name = "budgets"

urlpatterns = [
    path("", views.budget_list, name="list"),
    path("add/", views.budget_create, name="create"),
    path("clone/", views.budget_clone, name="clone"),
    path("<uuid:pk>/edit/", views.budget_edit, name="edit"),
    path("<uuid:pk>/delete/", views.budget_delete, name="delete"),
    path("plan/<uuid:pk>/submit/", views.budget_plan_submit, name="plan_submit"),
    path("plan/<uuid:pk>/approve/", views.budget_plan_approve, name="plan_approve"),
    path("plan/<uuid:pk>/reject/", views.budget_plan_reject, name="plan_reject"),
    path("plan/<uuid:pk>/lock/", views.budget_plan_lock, name="plan_lock"),
    path("plan/<uuid:pk>/unlock/", views.budget_plan_unlock, name="plan_unlock"),
    path("plan/amend/", views.budget_plan_amend, name="plan_amend"),
]
