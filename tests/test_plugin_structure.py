"""Structural checks for the plugin layout (a lightweight stand-in for `claude plugin validate`)."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
# Cost policy: Fable is never used, and "inherit" is not allowed because it could
# pick up an expensive session model. Opus is capped at "high" effort.
MODELS = {"haiku", "sonnet", "opus"}
EFFORTS = {"low", "medium", "high"}
PLUGIN_IGNORED_AGENT_FIELDS = {"hooks", "mcpServers", "permissionMode", "initialPrompt"}
PERSONAL_DATA_FILES = {"profile.json"}


def frontmatter(path: Path) -> dict:
    match = FRONTMATTER_RE.match(path.read_text(encoding="utf-8"))
    if not match:
        raise AssertionError(f"{path} has no YAML frontmatter")
    fields = {}
    for line in match.group(1).splitlines():
        if line and not line.startswith((" ", "#")) and ":" in line:
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip().strip('"')
    return fields


class Manifest(unittest.TestCase):
    def test_plugin_json(self):
        data = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(data["name"], "immo-finder")
        self.assertRegex(data["version"], r"^\d+\.\d+\.\d+$")

    def test_marketplace_json(self):
        data = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        self.assertIn("name", data["owner"])
        names = [p["name"] for p in data["plugins"]]
        self.assertIn("immo-finder", names)
        for plugin in data["plugins"]:
            self.assertTrue(plugin["source"].startswith("./"))

    def test_only_manifests_inside_claude_plugin_dir(self):
        entries = {p.name for p in (ROOT / ".claude-plugin").iterdir()}
        self.assertLessEqual(entries, {"plugin.json", "marketplace.json"})


class Skills(unittest.TestCase):
    def test_every_skill_has_name_and_description(self):
        skills = list((ROOT / "skills").glob("*/SKILL.md"))
        self.assertTrue(skills)
        for path in skills:
            fm = frontmatter(path)
            self.assertEqual(fm.get("name"), path.parent.name, path)
            self.assertTrue(fm.get("description"), path)
            self.assertLessEqual(len(fm["description"]), 1536, path)

    def test_every_skill_pins_an_allowed_model(self):
        for path in (ROOT / "skills").glob("*/SKILL.md"):
            fm = frontmatter(path)
            self.assertIn(fm.get("model"), MODELS, path)
            if "effort" in fm:
                self.assertIn(fm["effort"], EFFORTS, path)

    def test_side_effect_skills_are_user_only(self):
        # Skills that write personal data or contact landlords must not auto-trigger.
        for name in ("setup", "message", "search", "apply"):
            path = ROOT / "skills" / name / "SKILL.md"
            if path.exists():
                self.assertEqual(frontmatter(path).get("disable-model-invocation"), "true", path)


class Agents(unittest.TestCase):
    def test_agents_frontmatter(self):
        agents = list((ROOT / "agents").glob("*.md"))
        self.assertTrue(agents)
        for path in agents:
            fm = frontmatter(path)
            self.assertEqual(fm.get("name"), path.stem, path)
            self.assertNotIn(":", fm["name"])
            self.assertTrue(fm.get("description"), path)
            self.assertIn(fm.get("model"), MODELS, path)
            if "effort" in fm:
                self.assertIn(fm["effort"], EFFORTS, path)
            self.assertFalse(PLUGIN_IGNORED_AGENT_FIELDS & fm.keys(), path)


class CostPolicy(unittest.TestCase):
    def test_fable_and_top_efforts_never_appear_in_plugin_files(self):
        # Catches model overrides written in prose too (e.g. "launch with model: fable").
        banned = re.compile(r"\bfable\b|\beffort:\s*(xhigh|max)\b|\bclaude-fable", re.IGNORECASE)
        for folder in ("skills", "agents", "references", "scripts"):
            for path in (ROOT / folder).rglob("*"):
                if path.is_file() and path.suffix in {".md", ".py", ".json"}:
                    self.assertIsNone(banned.search(path.read_text(encoding="utf-8")), path)


class Privacy(unittest.TestCase):
    def test_no_personal_profile_in_repo(self):
        for name in PERSONAL_DATA_FILES:
            self.assertFalse(list(ROOT.rglob(name)), f"{name} must never be in the repository")

    def test_example_profile_uses_placeholder_contact(self):
        data = json.loads((ROOT / "profile.example.json").read_text(encoding="utf-8"))
        self.assertTrue(data["applicant"]["email"].endswith("@example.com"))


if __name__ == "__main__":
    unittest.main()
