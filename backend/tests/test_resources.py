from core.models import Task
from scheduling.resources import infer_task_resources, normalize_resource_capacities


def test_normalize_resource_capacities_singularizes_common_roles():
    assert normalize_resource_capacities({"engineers": 2, "writers": 1}) == {
        "engineer": 2,
        "writer": 1,
    }


def test_infer_task_resources_from_task_text_when_caps_exist():
    tasks = [
        Task(id="api_design", name="API Design and Specification", duration=10),
        Task(id="documentation", name="Technical Documentation", duration=15),
        Task(id="security_audit", name="Security Audit", duration=10),
    ]

    inferred = infer_task_resources(tasks, {"engineers": 2, "writer": 1})
    resources = {t.id: t.resources for t in inferred}

    assert resources["api_design"] == {"engineer": 1}
    assert resources["documentation"] == {"writer": 1}
    assert resources["security_audit"] == {"engineer": 1}
