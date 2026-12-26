from dataclasses import dataclass


@dataclass(frozen=True)
class Tool:
    name: str
    role: str
    scope: str

    @property
    def rollback(self) -> str:
        if self.name in ("edit", "restore"):
            return "Restore verified backup with a new approval"
        if self.scope == "workspace.read":
            return "No workspace changes"
        return "No automatic rollback"

    @property
    def verification(self) -> str:
        if self.name in ("test", "check", "test-installed", "git-init", "git-status"):
            return "exit-zero-or-json"
        if self.name in ("create", "edit", "restore", "project", "install-pins"):
            return "verified-publication"
        return "tool-success-and-text"


class Registry:
    def __init__(self):
        self.tools: dict[str, Tool] = {}
        self.disabled: set[str] = set()

    def register(self, tool: Tool) -> None:
        if tool.name in self.tools or tool.scope not in {
            "workspace.read",
            "workspace.replace",
            "developer.execute",
            "workspace.create",
            "desktop.launch",
            "desktop.control",
            "network.wikipedia",
            "network.public-pages",
            "mail.read",
            "mail.send",
        }:
            raise ValueError("Permission or name denied")
        self.tools[tool.name] = tool

    def require(self, action: str) -> Tool:
        if action not in self.tools or action in self.disabled:
            raise ValueError("Unknown or disabled tool")
        if "agent:" + self.tools[action].role in self.disabled:
            raise ValueError("Specialist disabled")
        return self.tools[action]


registry = Registry()
registry.register(Tool("app-window", "Desktop", "desktop.control"))
registry.register(Tool("notepad-text", "Desktop", "desktop.control"))
registry.register(Tool("open-document", "Files", "desktop.launch"))
registry.register(Tool("trash", "Files", "workspace.replace"))
registry.register(Tool("recover-file", "Files", "workspace.replace"))
registry.register(Tool("mkdir", "Files", "workspace.create"))
registry.register(Tool("settings-page", "Desktop", "desktop.launch"))
registry.register(Tool("public-site", "Browser", "network.public-pages"))
registry.register(Tool("audio-mute", "Desktop", "desktop.control"))
registry.register(Tool("volume", "Desktop", "desktop.control"))
registry.register(Tool("open-code", "Coding", "desktop.launch"))
registry.register(Tool("open-antigravity", "Coding", "desktop.launch"))
registry.register(Tool("summary", "Documents", "workspace.read"))
registry.register(Tool("convert", "Documents", "workspace.create"))
for op in ("copy", "move", "archive", "extract", "duplicates", "find"):
    registry.register(
        Tool(
            op,
            "Files",
            "workspace.read"
            if op in ("duplicates", "find")
            else "workspace.replace"
            if op == "move"
            else "workspace.create",
        )
    )
registry.register(Tool("project", "Coding", "workspace.create"))
registry.register(Tool("restore", "Recovery", "workspace.replace"))
registry.register(Tool("outline", "Coding", "workspace.read"))
for action, scope in [
    ("draft", "workspace.create"),
    ("event", "workspace.create"),
    ("inbox", "mail.read"),
    ("send-mail", "mail.send"),
]:
    registry.register(Tool(action, "Calendar" if action == "event" else "Email", scope))
registry.register(Tool("document", "Documents", "workspace.create"))
registry.register(Tool("calculator-test", "Coding", "developer.execute"))
registry.register(Tool("reading-tab", "Browser", "network.public-pages"))
registry.register(Tool("browse", "Browser", "network.public-pages"))
registry.register(Tool("window", "Desktop", "desktop.control"))
registry.register(Tool("clipboard", "Desktop", "desktop.control"))
for name in ("test", "test-installed", "install-pins", "check", "git-init", "git-status"):
    registry.register(Tool(name, "Coding", "developer.execute"))
registry.register(Tool("read", "Coding", "workspace.read"))
registry.register(Tool("edit", "Coding", "workspace.replace"))
for spec in [
    Tool("create", "Files", "workspace.create"),
    Tool("search", "Files", "workspace.read"),
    Tool("preview", "Documents", "workspace.read"),
    Tool("inspect", "Coding", "workspace.read"),
    Tool("launch", "Desktop", "desktop.launch"),
    Tool("web-search", "Research", "network.public-pages"),
    Tool("research", "Research", "network.wikipedia"),
]:
    registry.register(spec)
