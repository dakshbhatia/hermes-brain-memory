"""Brain memory provider for a single person's local Hermes CLI profile."""

from contextvars import ContextVar
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import logging
import re
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from uuid import UUID

from agent.memory_provider import MemoryProvider
from agent.secret_scope import get_secret
from agent.session_source import session_source_for
from gateway.owner_identity import host_owner_subject
from gateway.session_context import get_session_env
from gateway.session_display import admission_submission, worker_display_kwargs
from gateway.session_finite import finite_turn_required
from gateway.session_ingress import viewer_turn
from gateway.session_policy import active_policy

from . import brain as client


LOG = logging.getLogger(__name__)
# One warning per process for this plugin, also when Hermes loads it again. The local plugin has its own.
_METADATA_WARNING = vars(logging.getLogger("brain.hermes")).setdefault("_metadata_warning_hosted", Lock())
CONFIG = ("BRAIN_API_BASE_URL", "BRAIN_API_KEY", "BRAIN_PERSON", "BRAIN_PROJECT")
# Off by default: only the person's prompts are saved. BRAIN_SAVE_REPLIES=1 in the profile saves the agent's
# final replies too, which sends them to the hosted service.
SAVE_REPLIES = "BRAIN_SAVE_REPLIES"
LOCAL_CHAT = re.compile(r"local-[a-f0-9]{64}")
SUBMIT_ID = re.compile(r"[a-f0-9]{32}")
# Hermes marks every typed message with the first two keys. It adds the others to queued messages that it joins into
# one row, to a large paste and to a quoted reply.
TYPED_KEYS = {"submission_id", "gateway_input_owner"}
KNOWN_KEYS = TYPED_KEYS | {"presentation", "submission_ids", "title_preview", "reply_to", "reply_expected"}
# How the texts begin that Hermes writes itself and marks like a typed message, with their place in Hermes 1.1.1.
# 0.23.6, 1.0.8 and main of December 27, 2026 use the same words. The local plugin has the same list. Every entry is a
# whole opening, because a person can type a bracket too.
HERMES_OPENINGS = re.compile("|".join((
    # /goal: hermes_cli/goals/manager.py:77, 127 and, since 1.0.8, 117. In 0.23.6: hermes_cli/goals.py:61 and 98
    r"\[Continuing toward your standing goal\]",
    r"\[Continuing toward your standing goal — a quality gate failed\]",
    r"\[Checking the blocker on your paused goal\]",
    # /goal with the words of the message before it: hermes_cli/goals/manager.py:1072. In 1.0.8: 1079. In 0.23.6:
    # hermes_cli/goals.py:965
    r"\[Goal set\] Continue with the goal you were just given",
    # The same loop on a task board: hermes_cli/goals/kanban_loop.py:15 and 28
    r"\[Continuing toward this kanban task — judge says it is not done yet\]",
    r"\[The work looks complete, but the task is still open\]",
    r"\[/loop wakeup #",  # /loop: hermes_cli/loops.py:49 and 61
    r"\[Heartbeat — recurring instruction, fires every ",  # /heartbeat: hermes_cli/heartbeat.py:24
    r"\[/plan — plan mode\]",  # /plan: agent/plan_prompt.py:71
    r"\[/learn\] The user wants you to learn a reusable skill from ",  # /learn: agent/learn_prompt.py:157
    r"\[/init\] The user wants you to (?:generate an|UPDATE the existing) AGENTS\.md",  # hermes_cli/init_command.py:36
    r"Set up the '[^\n]*' automation for me \(automation blueprint '",  # /blueprint: hermes_cli/blueprint_cmd.py:118
    r'\[IMPORTANT: The user has invoked the "',  # a skill's command: agent/skill_commands.py:379 and 972
    r"\[System note: ",  # /browser: hermes_cli/cli_commands_mixin.py:314 and 337. A resumed turn: gateway/run.py:1067
    # A background result joined with a typed message, since 1.0.8: gateway/session_queue_batch.py:122
    r"\[Internal notification, not user input\]",
    r"\[User message\]",
)))
# The whole line that Hermes puts between a typed message and what it reads for an @ reference, the same in every
# version: agent/context_references.py:360 and 362. In 0.23.6: 278 and 280
HERMES_ATTACHES = re.compile(r"(?:\A|\n\n)--- (?:Context Warnings|Attached Context) ---\n")
# The whole first line that Hermes writes when the typed text begins with the path of a file. The typed words follow on
# the next line: hermes_cli/cli_tui_runtime_mixin.py:163. In 1.0.8: 150. In 0.23.6: 137. The path is always a full one.
HERMES_NAMES_FILE = re.compile(r"\A\[User attached file: /[^\n]*\](?:\n|\Z)")


def local_cli():
    policy = active_policy()
    return (policy is not None and policy.source == policy.platform == "cli"
            and session_source_for("cli") == "cli" and finite_turn_required() is False
            and get_session_env("HERMES_SINGLE_QUERY_SESSION", "") != "1")


def typed_part(text):
    """The message without what Hermes writes around it: the text of a file, folder or page, and the line of a file."""
    return HERMES_NAMES_FILE.sub("", HERMES_ATTACHES.split(text, maxsplit=1)[0])


def turn_digest(text):
    if (type(text) is not str or not 0 < len(text) <= 98_304 or not text.strip()
            or "\x00" in text or text.lstrip().startswith("/")):
        return None
    try:
        raw = text.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return hashlib.sha256(raw).digest() if len(raw) <= 98_304 else None


class BrainMemory(MemoryProvider):
    name = "brain"

    def __init__(self):
        self.directory = Path(__file__).resolve().parent
        self.session = None
        self.owner = None
        self.route = None
        self.chat = None
        self.turn = ContextVar("brain_hermes_turn", default=None)
        self.last_turn_number = 0
        self.env = {}
        self.save_replies = False

    def binding_path(self):
        legacy = self.directory / "brain-binding.json"
        if legacy.is_file() or not (self.directory / "brain-native-provider").is_file():
            return legacy
        return self.directory.parents[1] / "brain-memory" / "brain-binding.json"

    def is_available(self):
        return self.binding_path().is_file()

    def initialize(self, session_id, **context):
        self.session = None
        self.turn.set(None)
        self.last_turn_number = 0
        self.env = {}
        self.save_replies = False
        home = context.get("hermes_home")
        owner = host_owner_subject()
        chat = context.get("chat_id")
        route = context.get("gateway_session_key")
        if (not home or not session_id or context.get("platform") != "cli" or context.get("agent_context") != "primary"
                or context.get("parent_session_id") or context.get("thread_id")
                or (Path(home) / "plugins" / self.name).resolve() != self.directory
                or not owner or context.get("chat_type") != "dm" or context.get("user_id") != owner
                or not isinstance(chat, str) or not LOCAL_CHAT.fullmatch(chat)
                or not isinstance(route, str) or not route.endswith(f":local:dm:{chat}")):
            return
        # Resolve credentials in the owning Hermes profile once. Its worker never inherits another profile's env.
        self.env = {k: value for k in CONFIG if (value := get_secret(k))}
        self.save_replies = get_secret(SAVE_REPLIES) == "1"
        self.session = session_id
        self.owner = owner
        self.route = route
        self.chat = chat

    def on_session_switch(self, new_session_id, **kwargs):
        if self.session:
            self.session = new_session_id
        self.turn.set(None)
        self.last_turn_number = 0

    def get_tool_schemas(self):
        return []

    def on_turn_start(self, turn_number, message, **context):
        self.turn.set(None)
        if type(turn_number) is not int or turn_number <= self.last_turn_number:
            return
        self.last_turn_number = turn_number
        viewer = viewer_turn.get()  # set by Hermes only for submissions by a viewer, never for automation
        if (self.session and local_cli() and viewer is not None and viewer.route == self.route
                and viewer.source.platform.value == "local" and viewer.source.chat_type == "dm"
                and viewer.source.user_id == self.owner and viewer.source.chat_id == self.chat
                and not worker_display_kwargs().get("persist_user_display_kind")
                and context.get("author_is_bot") is False
                and context.get("author_id") == self.owner and not context.get("author_name")):
            # Hermes copies the turn's context into both its recall and background sync workers.
            # A later turn may start while this one's sync is queued. Only the digest crosses that boundary.
            digest = turn_digest(message)
            if digest is not None:
                self.turn.set((self.session, digest, Lock()))

    def _turn_claim(self, session_id, text):
        claim = self.turn.get()
        if (claim and session_id == self.session == claim[0] and local_cli()
                and turn_digest(text) == claim[1]):
            return claim[2]
        return None

    def prefetch(self, query, *, session_id=""):
        if self._turn_claim(session_id, query) is None or not (typed := typed_part(query)).strip():
            return ""
        try:
            settings = self._settings(timeout=3.0)
            return client.agent_recall(settings, typed.replace(settings.key, "[redacted:brain_api_key]"))
        except client.BrainError as error:
            LOG.warning("Brain recall unavailable (HTTP %s)", error.status)
            return ""

    @staticmethod
    def _typed_at(message_id, marks, timestamp):
        """When the message was typed, or None when Hermes marks it in a way that Brain does not know."""
        joined, owner = marks.get("submission_ids", []), marks.get("gateway_input_owner")
        if (not TYPED_KEYS <= set(marks) <= KNOWN_KEYS or marks.get("presentation", "user") != "user"
                or not isinstance(joined, list) or not isinstance(owner, str)
                or not all(isinstance(value, str) and SUBMIT_ID.fullmatch(value)
                           for value in (message_id, marks["submission_id"], *joined))
                or type(timestamp) not in (float, int)):
            return None
        try:
            if UUID(owner).version != 5:
                return None
            return datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except (ValueError, OSError, OverflowError):
            return None

    def sync_turn(self, user_content, assistant_content, *, session_id="", messages=None, turn_author=None):
        claim = self._turn_claim(session_id, user_content)
        if (claim is None or not isinstance(turn_author, dict) or turn_author.get("id") != self.owner
                or turn_author.get("is_bot") is not False or turn_author.get("name") or not isinstance(messages, list)):
            return
        # A tool loop can end with assistant/tool rows. Only the last human row may attest this turn.
        user = next((m for m in reversed(messages) if isinstance(m, dict) and m.get("role") == "user"), None)
        if not user or user.get("content") != user_content or user.get("display_kind"):
            return
        metadata = user.get("display_metadata")
        marks = metadata if isinstance(metadata, dict) else {}
        if marks.get("presentation") == "notice":  # a result that Hermes delivers, never typed words
            return
        # Hermes joins queued messages with an empty line. One part that it wrote itself is enough to leave the row out.
        typed = typed_part(user_content)
        parts = typed.split("\n\n") if "submission_ids" in marks else [typed]
        if not typed.strip() or any(HERMES_OPENINGS.match(part) for part in parts):
            return
        message_id = user.get("platform_message_id")
        at = self._typed_at(message_id, marks, user.get("timestamp"))
        if at is None:
            if _METADATA_WARNING.acquire(blocking=False):
                LOG.warning("Brain saved nothing: this version of Hermes marks messages in a way that Brain "
                            "does not know yet. Update the Brain plugin.")
            return
        ids = {key: marks[key] for key in ("submission_id", "submission_ids") if key in marks}
        if admission_submission(SimpleNamespace(message_id=message_id)) != ids:
            return
        event = "hermes-" + hashlib.sha256(f"{session_id}:{message_id}".encode()).hexdigest()
        if not claim.acquire(blocking=False):  # consumed even when the outcome is unknown
            return
        try:
            settings = self._settings(timeout=10.0)
            settings.save(typed.replace(settings.key, "[redacted:brain_api_key]"), event_id=event, at=at)
        except client.SaveUnknown:
            LOG.warning("Brain save outcome unknown; no automatic resend (event %s, at %s)", event, at)
            return
        except client.BrainError as error:
            LOG.warning("Brain save unavailable (HTTP %s)", error.status)
            return
        if not self.save_replies or not isinstance(assistant_content, str) or not assistant_content.strip():
            return
        # The reply follows its saved prompt once, under the same turn's claim; it is never resent either.
        reply_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            settings.save(assistant_content.replace(settings.key, "[redacted:brain_api_key]"), "assistant",
                          event_id=event, at=reply_at)
        except client.SaveUnknown:
            LOG.warning("Brain reply save outcome unknown; no automatic resend (event %s, at %s)", event, reply_at)
        except client.BrainError as error:
            LOG.warning("Brain reply save unavailable (HTTP %s)", error.status)

    def _settings(self, *, timeout):
        # Read the binding again so a revoked, removed or replaced local connection takes effect on the next turn.
        binding = self.binding_path()
        if (self.directory / "brain-native-provider").is_file():
            if binding.parent != self.directory and (binding.parent / "pending.json").exists():
                raise client.BrainError("The issuer has not confirmed this Brain connection.")
            from hermes_cli.config import load_config_readonly
            plugins = load_config_readonly()["plugins"]
            if "brain-memory" not in plugins["enabled"] or "brain-memory" in plugins.get("disabled", []):
                raise client.BrainError("The profile has disabled the Brain plugin.")
        bound = client.agent_settings(binding, env=self.env)
        return replace(bound, request_timeout=timeout)


def register(ctx):
    ctx.register_memory_provider(BrainMemory())
