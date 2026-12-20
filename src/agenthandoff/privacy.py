"""Conservative text gate used at ingestion and again before publication.

A match for credentials or hidden context rejects the entire message. Masking
only one line could leave a multiline secret or the rest of a pasted prompt.
"""

from __future__ import annotations

import re
import unicodedata

MAX_TEXT = 128 * 1024

_INTERNAL = re.compile(
    r"(?im)^[ \t]*(?:(?:#+[ \t]*)?AGENTS\.md instructions\b|You are (?:Codex|Claude Code)\b|"
    r"Another language model started|(?:system|developer) (?:prompt|message)\s*[:：]|"
    r"::browser-complete\b)|"
    r"</?(?:system(?:-reminder)?|developer|analysis|thinking|think|reasoning|"
    r"environment_context|permissions(?:_instructions)?|instructions|subagent[^>\s]*|"
    r"recommended_plugins|tool_(?:use|output|result|call)|function_call|task-notification|"
    r"local-command[^>\s]*|command-(?:name|message|args)|user_action|"
    r"turn_aborted|session-start-hook|ide_selection|ide_opened_file|"
    r"script|iframe|object|embed|img|style|"
    r"app-context|skills(?:_instructions)?|context|agent_message|"
    r"send_user_message[^>\s]*|request_user_input[^>\s]*)(?=[\s>/])|"
    r"<\|(?:im_start|im_end|system|assistant|endoftext)\|>|"
    r"\b(?:encrypted_content|base_instructions|internal_chat_message_metadata|"
    r"reasoning_content|model_editable_context|tool_use_id)\b"
)
_SECRET = re.compile(
    r"(?i)-----\s*(?:BEGIN|END)\b|ssh-(?:rsa|ed25519)\s|"
    r"\bbearer\s+[a-z0-9+/_=.-]{10,}|"
    r"(?<![a-z0-9])(?:sk-[a-z0-9_-]{12,}|gh[pousr]_[a-z0-9_]{12,}|"
    r"github_pat_[a-z0-9_]{12,}|(?:AKIA|ASIA)[a-z0-9]{16}|AIza[\w-]{30,}|"
    r"xox[baprs]-[\w-]{10,}|ya29\.[\w.-]{10,}|eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]+)|"
    r"(?<![a-z0-9])(?:api[-_ ]?key|access[-_ ]?key(?:[-_ ]?id)?|"
    r"(?:(?:access|id|auth|refresh|session|personal|secret)[-_ ]?)?token|"
    r"session[-_ ]?id|(?:client[-_ ]?)?secret|private[-_ ]?key|"
    r"password|passphrase|passwd|pwd|authorization|(?:set-)?cookie|credential[s]?|"
    r"密码|密碼|密钥|金钥|私钥|口令|令牌|パスワード|秘密鍵|トークン)"
    r"[\s'\x22\x60*]{0,20}(?:[:=：]|is\s|是|为|は|\n)|"
    r"[?&](?:sig|signature|key|code|token|x-amz-signature)=|"
    r"\b(?:auth\.json|credentials?\.json|id_rsa|id_ed25519)\b|"
    r"(?<![\w-])\.env(?:\b|$)|data:(?:image|application|audio|video)/|"
    r"!\[[^\]\r\n]{0,255}\]\(\s*(?:https?:|//|file:)|"
    r"(?<![a-z0-9])(?:[a-z0-9+/]{160,}={0,2})"
)
# A visible chat can itself contain pasted tool logs. Do not export raw logs.
_LOG = re.compile(
    r"(?im)^[ \t]*(?:PS [a-z]:\\|(?:[a-z]:\\|/)[^\r\n]{0,150}>\s|"
    r"Traceback \(most recent call last\)|File \x22[^\r\n]+\x22, line \d+|"
    r"Chunk ID:|Process exited with code|Original token count:|Wall time:|"
    r"(?:stdout|stderr|command output|terminal output)\s*[:：]|"
    r"\{\s*\x22(?:timestamp|type|payload|tool_calls)\x22\s*:)|"
    r"(?m:^[ \t]*(?:\x60{3}|~~~)(?:console|shell-session|terminal|log)\b)"
)
_USERINFO = re.compile(r"://[^\s/<>\x22]{1,180}@[^\s/]+")
_EMAIL = re.compile(r"(?i)[\w.+-]{1,64}@[\w.-]{1,128}\.[a-z]{2,}")
_PHONE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[ -]?(?:\d[ ()-]?){8,15}\d|"
    r"(?:\+1[- .]?)?\(?\d{3}\)?[ -]\d{3}[ -]\d{4}|"
    r"1[3-9]\d{9}|0[789]0[- ]?\d{4}[- ]?\d{4})(?!\d)"
)
_HOME = re.compile(
    r"(?i)(?:[a-z]:[\\/]+(?:users|documents and settings)[\\/]+|"
    r"/(?:home|users)/|/mnt/[a-z]/users/)[^\\/\r\n\t\x60\x22<>()\[\]]+"
)
_ABSOLUTE = re.compile(
    r"(?i)(?<![\w/+])(?:[a-z]:[\\/]+|\\\\[^\\/\s]+[\\/]|"
    r"/(?:root|var|tmp|opt|private|mnt|volumes|srv|etc)/)[^\r\n\t\x60\x22<>()\[\]]+"
)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]")
_HIDDEN = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")


def _blocked(text: str) -> bool:
    return bool(
        _CONTROL.search(text)
        or _INTERNAL.search(text)
        or _SECRET.search(text)
        or _LOG.search(text)
        or ("@" in text and _USERINFO.search(text))
    )


def _identifiable(text: str) -> bool:
    return bool(
        ("@" in text and _EMAIL.search(text))
        or (("/" in text or "\\" in text) and (_HOME.search(text) or _ABSOLUTE.search(text)))
        or _PHONE.search(text)
    )


def unsafe(text: str) -> bool:
    """Return True for residual sensitive markers, including in generated files."""
    if not isinstance(text, str) or _HIDDEN.search(text):
        return True
    probe = unicodedata.normalize("NFKC", text)
    return _blocked(probe) or _identifiable(probe)


def clean(text: str) -> str:
    """Return public text only. An empty return means omit the message."""
    if not isinstance(text, str) or len(text) > MAX_TEXT:
        return ""
    text = _HIDDEN.sub("", text).strip()
    probe = unicodedata.normalize("NFKC", text)
    if not text or _blocked(probe):
        return ""
    if not _identifiable(probe):
        return text
    text = _HOME.sub("~", text)
    text = _ABSOLUTE.sub("[path]", text)
    text = _EMAIL.sub("[redacted]", text)
    text = _PHONE.sub("[redacted]", text)
    return "" if unsafe(text) else text
