"""Regression test for issue #29.

docs/setup.md and docs/architecture.md still described the base Ingress
as having no ``ingressClassName`` and relying on a cluster-wide default
IngressClass. That was true before the #9 fix (commit 5bdf6bc), but
``k8s/base/ingress.yaml`` now hard-codes a concrete ``ingressClassName``
(see ``test_base_ingress_has_a_default_ingress_class`` in
test_manifests.py). A user following the stale docs would provision a
cluster with *a* default IngressClass instead of one that actually
serves the class the rendered Ingress names, and the PR URL would never
resolve.
"""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent


def _read(relpath):
    return (REPO_ROOT / relpath).read_text()


def _base_ingress_class():
    ingress = yaml.safe_load(_read("k8s/base/ingress.yaml"))
    ingress_class = ingress["spec"].get("ingressClassName")
    assert ingress_class, "k8s/base/ingress.yaml has no ingressClassName set"
    return ingress_class


def test_setup_prerequisites_name_the_actual_ingress_class():
    ingress_class = _base_ingress_class()
    setup = _read("docs/setup.md")

    assert "without an `ingressClassName`" not in setup, (
        "docs/setup.md still tells users a default IngressClass is enough, "
        f"but k8s/base/ingress.yaml hard-codes ingressClassName: {ingress_class}"
    )
    assert "has no class set" not in setup, (
        "docs/setup.md still claims the base Ingress has no class set, but "
        f"it sets ingressClassName: {ingress_class}"
    )
    assert ingress_class in setup, (
        "docs/setup.md prerequisites must name the actual ingress class "
        f"({ingress_class}) the base Ingress requires"
    )


def test_architecture_known_limitations_do_not_claim_no_ingress_class():
    ingress_class = _base_ingress_class()
    architecture = _read("docs/architecture.md")

    assert "has no `ingressClassName`" not in architecture, (
        "docs/architecture.md Known limitations still claims the Ingress "
        f"has no ingressClassName, but it is set to {ingress_class} in "
        "k8s/base/ingress.yaml"
    )
    assert "relies on a default IngressClass" not in architecture, (
        "docs/architecture.md still describes the Ingress as relying on a "
        f"default IngressClass, but it hard-codes ingressClassName: {ingress_class}"
    )
