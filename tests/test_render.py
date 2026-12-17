import pytest

from previewctl.render import (
    preview_host,
    render_kustomization,
    render_namespace,
    write_overlay,
)


def render(**overrides):
    kwargs = {
        "namespace": "preview-app-pr-12",
        "base": "../../base",
        "image": "app",
        "tag": "pr-12",
        "pr": 12,
        "host": "pr-12.preview.example.com",
    }
    kwargs.update(overrides)
    return render_kustomization(**kwargs)


class TestRenderKustomization:
    def test_contains_all_wiring(self):
        out = render()
        assert "namespace: preview-app-pr-12" in out
        assert "- ../../base" in out
        assert "name: app" in out
        assert "newTag: pr-12" in out
        assert "value: pr-12.preview.example.com" in out

    def test_carries_preview_labels(self):
        out = render(pr=7)
        assert 'preview.env/platform: "true"' in out
        assert 'preview.env/pr: "7"' in out

    def test_targets_ingress_host_patch(self):
        out = render()
        assert "kind: Ingress" in out
        assert "path: /spec/rules/0/host" in out

    def test_ingress_class_is_configurable(self):
        # The IngressClass must be a kustomize-patchable value, the same
        # way the host already is, so a per-PR overlay can override the
        # base's default instead of being stuck with it.
        out = render(ingress_class="nginx")
        assert "path: /spec/ingressClassName" in out
        assert "value: nginx" in out

    def test_no_ingress_class_patch_when_not_requested(self):
        assert "ingressClassName" not in render()

    @pytest.mark.parametrize("field", ["namespace", "image", "tag", "host"])
    def test_rejects_empty_required_fields(self, field):
        with pytest.raises(ValueError, match=field):
            render(**{field: ""})

    def test_rejects_invalid_pr(self):
        with pytest.raises(ValueError):
            render(pr=0)

    def test_no_new_name_by_default(self):
        assert "newName" not in render()

    def test_new_name_replaces_base_image(self):
        out = render(image="preview-app", new_name="ghcr.io/o/r/preview-app")
        assert (
            "  - name: preview-app\n"
            "    newName: ghcr.io/o/r/preview-app\n"
            "    newTag: pr-12\n"
        ) in out

    def test_rejects_blank_new_name(self):
        with pytest.raises(ValueError, match="new_name"):
            render(new_name=" ")

    def test_lists_namespace_manifest_as_resource(self):
        # Without it, kubectl apply -k fails with 'namespaces ... not found'.
        assert "  - namespace.yaml\n" in render()


class TestRenderNamespace:
    def test_is_a_namespace_object(self):
        out = render_namespace("preview-app-pr-12")
        assert "kind: Namespace" in out
        assert "name: preview-app-pr-12" in out

    def test_rejects_empty_namespace(self):
        with pytest.raises(ValueError):
            render_namespace(" ")


class TestPreviewHost:
    def test_builds_host(self):
        assert preview_host(12, "preview.example.com") == "pr-12.preview.example.com"

    def test_strips_domain_whitespace_and_dots(self):
        assert preview_host(1, " preview.example.com. ") == "pr-1.preview.example.com"

    def test_rejects_empty_domain(self):
        with pytest.raises(ValueError):
            preview_host(1, "  ")

    def test_rejects_invalid_pr(self):
        with pytest.raises(ValueError):
            preview_host(0, "preview.example.com")


class TestWriteOverlay:
    def test_writes_kustomization_file(self, tmp_path):
        write_overlay(tmp_path / "pr-12", render(), "preview-app-pr-12")
        written = (tmp_path / "pr-12" / "kustomization.yaml").read_text()
        assert "namespace: preview-app-pr-12" in written
        ns = (tmp_path / "pr-12" / "namespace.yaml").read_text()
        assert "name: preview-app-pr-12" in ns

    def test_creates_missing_parents(self, tmp_path):
        write_overlay(tmp_path / "deep" / "nested" / "pr-1", render(), "preview-app-pr-1")
        assert (tmp_path / "deep" / "nested" / "pr-1" / "kustomization.yaml").exists()
