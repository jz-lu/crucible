#!/usr/bin/env python3
"""Crucible client: private local workspaces and explicit result submission.

Python 3.11+, standard library only. Run --help for commands. Downloaded
protocol source is a reference artifact; this client never executes it.
"""
import argparse
import hashlib
from http.client import HTTPException as HTTPTransferError
import ipaddress
import json
import math
import os
from pathlib import Path, PurePosixPath
import platform
import re
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID, uuid4
import webbrowser

DEFAULT_SERVER = "http://127.0.0.1:8000"
DEFAULT_CONFIG = Path.home() / ".config" / "crucible" / "config.json"
MAX_RESPONSE = 2 * 1024 * 1024
MAX_SOURCE_FILE = 5 * 1024 * 1024
MAX_SOURCE_BYTES = 25 * 1024 * 1024
MAX_SOURCE_WIRE = 32 * 1024 * 1024
# Current and historical profile manifests share this response (8.78 MB at the
# December 2026 release). Keep a finite read budget with room for live progress;
# the native catalogue regression checks actual uncompressed response bytes.
MAX_CATALOGUE_RESPONSE = 16 * 1024 * 1024
MAX_CHALLENGE_RESPONSE = 8 * 1024 * 1024
# Up to 50 bounded specifications plus reviewer notes/evidence per history page.
MAX_PROPOSAL_RESPONSE = 8 * 1024 * 1024
MAX_SPECIFICATION = 48 * 1024
MAX_PROPOSAL_GUIDE = 64 * 1024
PROPOSAL_GUIDE = "/api/protocol/proposal-guide"
MAX_AGENT_PIPELINE = 64 * 1024
MAX_NOTE_LIST_RESPONSE = 8 * 1024 * 1024
MAX_NOTEBOOK_RESPONSE = 8 * 1024 * 1024
MAX_NOTE_WORKSPACE = 2 * 1024 * 1024
MAX_NOTE_DOWNLOAD = 514 * 1024 * 1024
MAX_NOTE_CONTENT = 384 * 1024
NOTEBOOK = "/api/notebook"
RESEARCH_REQUESTS = NOTEBOOK + "/research-requests"
RESEARCH_PURPOSES = ("general_proposal", "map_nomination", "scoring_nomination",
                     "visualization_nomination", "highlight_nomination", "procedure")
RESEARCH_SUBMIT = "research:submit"
DEFAULT_SCOPES = ("challenges:read", "challenges:write", "methods:read", "methods:write",
                  "submissions:read", "submissions:write", "proposals:read", "proposals:write",
                  "notes:read", "notes:rate")
NOTEBOOK_SCOPES = ("notebook:read", "notebook:write", "notebook:publish")
BOUNTY_SCOPES = ("bounties:read", "bounties:write", "bounties:spend")
POINTS_SCOPES = ("points:read",)
SCOPES = DEFAULT_SCOPES + NOTEBOOK_SCOPES + BOUNTY_SCOPES + POINTS_SCOPES + (RESEARCH_SUBMIT,)
AGENT_PIPELINE = "/api/agent/pipeline"
AGENT_GUIDANCE = "/api/agent/guidance/"
PROPOSALS = "/api/protocol/proposals"
METHOD_TODO = "CRUCIBLE_METHOD_TODO"
RECIPE_PATH = "attack/reproduce.json"

# Only schema field names can appear in validation diagnostics. Unknown JSON
# keys and arbitrary server messages can contain submitted secrets or terminals
# controls, so they are never copied into the client error output.
PROPOSAL_FIELDS = frozenset("specification format name version summary algorithms setup keygen encapsulate decapsulate parameters tier_meaning supported_tiers kind min max step values mapping distribution reuse encoding public_key ciphertext shared_secret shared_secret_bytes correctness failure_bound policy_id failure_bound_exponent justification statement conditions configuration_coverage derivation private_key argument scope evidence security notion model claim assumptions tier_design parameter_progression cost_tradeoff fixed_correctness endpoint_status endpoint_target endpoint_evidence intermediate_steps parameter_selection objective constraints security_model search_domain comparison_evidence tradeoffs_and_uncertainty implementation url sha256 artifact_sha256 runtime entrypoint references title _instructions idempotency_key expected_revision content_sha256 range list".split())


def proposal_field_errors(raw):
    try:
        document = json.loads(raw)
        errors = document.get("errors", [])
        if not isinstance(errors, list):
            return []
    except (ValueError, AttributeError):
        return []
    result = []
    for error in errors[:50]:
        if not isinstance(error, dict) or not isinstance(error.get("path"), str):
            continue
        parts = error["path"].split(".")[:12]
        safe = [part if part in PROPOSAL_FIELDS or re.fullmatch(r"[0-9]{1,4}", part)
                else "<unknown-field>" for part in parts]
        result.append({"path": ".".join(safe) or "specification",
                       "message": "Check this field's required type and bounds in schema.json; remove unknown fields."})
    return result


class ClientError(ValueError):
    def __init__(self, message, code="client_error", data=None):
        super().__init__(message)
        self.code, self.data = code, data


def retry_after_seconds(value):
    """Accept bounded delta-seconds only; never expose arbitrary header text."""
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}", value):
        value = int(value)
    return value if type(value) is int and 0 <= value <= 86400 else None


def origin(value):
    try:
        parts = urlsplit(value)
        port = parts.port
    except (ValueError, TypeError):
        raise ClientError("Use an absolute HTTPS server origin.") from None
    if (parts.scheme not in {"https", "http"} or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.path not in {"", "/"} or parts.query or parts.fragment):
        raise ClientError("Server must be an origin without credentials, a path, query or fragment.")
    host = parts.hostname.lower()
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    if parts.scheme == "http" and not loopback:
        raise ClientError("HTTP is allowed only for loopback development servers; use HTTPS.")
    if any(character.isspace() for character in value) or "\\" in value:
        raise ClientError("Invalid server origin.")
    host = "[" + host + "]" if ":" in host else host
    suffix = "" if port in (None, 443 if parts.scheme == "https" else 80) else ":" + str(port)
    return parts.scheme + "://" + host + suffix


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def load_json(path, limit=MAX_RESPONSE):
    path = Path(path)
    if path.is_symlink():
        raise ClientError("Refusing to read a symbolic link: " + path.name)
    try:
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise ClientError("File exceeds its size limit: " + path.name)
        value = json.loads(raw.decode("utf-8-sig"), parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (OSError, UnicodeError, ValueError):
        raise ClientError("Cannot read a valid JSON file: " + path.name) from None
    if not isinstance(value, dict):
        raise ClientError("Expected a JSON object in " + path.name)
    return value


def private_write(path, data, *, overwrite=True):
    """Atomic 0600 write; do not follow a destination or parent symlink."""
    path = Path(path).absolute()
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ClientError("Refusing to write through a symbolic link.")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".crucible-", delete=False) as stream:
            temporary = Path(stream.name)
            os.chmod(temporary, 0o600)
            stream.write(data if isinstance(data, bytes) else data.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        if overwrite:
            os.replace(temporary, path)
        else:
            # Publish the complete private file atomically only if still absent.
            # Another import or user edit during network work must not be lost.
            os.link(temporary, path)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def save_json(path, value, *, exclusive=False):
    private_write(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", overwrite=not exclusive)


def configuration(path):
    path = Path(path).expanduser()
    if not path.exists():
        return {"format": "crucible-client-config-v1", "servers": {}}
    if path.stat().st_mode & 0o077:
        raise ClientError("Credential file must be private. Set its permissions to 600 before continuing.")
    value = load_json(path, 65536)
    if value.get("format") != "crucible-client-config-v1" or not isinstance(value.get("servers"), dict):
        raise ClientError("Unsupported credential file format.")
    return value


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def private_download(response, destination, limit):
    """Stream an authenticated archive to an atomic private file."""
    path = Path(destination).expanduser().absolute()
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ClientError("Refusing to write through a symbolic link.")
    if response.headers.get("X-Crucible-Notebook-Format") != "crucible-theory-local-v1":
        raise ClientError("The server did not return a notebook archive. Update the client and server together.")
    try:
        notes = int(response.headers.get("X-Crucible-Note-Count", ""))
        length = int(response.headers.get("Content-Length", ""))
        if not 0 <= notes <= 2147483647 or not 1 <= length <= limit:
            raise ValueError
    except ValueError:
        raise ClientError("The notebook archive has invalid transfer metadata.") from None
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".crucible-", delete=False) as output:
            temporary = Path(output.name)
            os.chmod(temporary, 0o600)
            size = 0
            while chunk := response.read(min(65536, length - size + 1)):
                size += len(chunk)
                if size > length:
                    raise ClientError("The notebook archive exceeded its announced size.")
                output.write(chunk)
            if size != length:
                raise ClientError("The notebook archive was incomplete. The previous file was preserved.")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        return {"status": "exported", "notes": notes, "bytes": size, "path": str(path)}
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class Client:
    def __init__(self, server, config_path=DEFAULT_CONFIG):
        self.server, self.config_path = origin(server), Path(config_path).expanduser()
        self.expected_handle = None
        self.expected_scopes = None
        # Environment proxy settings must not redirect loopback credentials.
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def request(self, path, body=None, *, auth=True, raw=False, download_to=None):
        if not isinstance(path, str) or not path.startswith("/") or path.startswith("//") or "\\" in path:
            raise ClientError("Only same-origin API paths are allowed.")
        parts = urlsplit(path)
        if parts.scheme or parts.netloc or parts.fragment:
            raise ClientError("Only same-origin API paths are allowed.")
        if download_to is not None and (parts.path != NOTEBOOK + "/export" or body is not None or not auth
                or Path(download_to).expanduser().absolute() == self.config_path.absolute()):
            raise ClientError("Use a separate output file for an authenticated notebook export.")
        headers = {"Accept": "application/json", "User-Agent": "crucible-cli/1"}
        if auth:
            credential = configuration(self.config_path)["servers"].get(self.server)
            if not isinstance(credential, dict) or not isinstance(credential.get("access_token"), str):
                raise ClientError("Connect this server first with the login command.", "login_required")
            if self.expected_handle is not None and credential.get("handle") != self.expected_handle:
                if self.expected_scopes is not None:
                    raise ClientError("The connected account changed. Restore the bounty workspace account before retrying.", "bounty_account_changed")
                raise ClientError("The connected account changed. Reconnect the original proposal author before retrying.", "proposal_account_changed")
            if self.expected_scopes is not None:
                scopes = credential.get("scopes")
                if not isinstance(scopes, list) or any(not isinstance(scope, str) for scope in scopes) or sorted(scopes) != self.expected_scopes:
                    raise ClientError("The connection permissions changed. Restore the frozen bounty permissions before retrying.", "bounty_scopes_changed")
            expiry = credential.get("expires_at")
            if not isinstance(expiry, (int, float)) or not math.isfinite(expiry) or expiry <= time.time():
                raise ClientError("This connection expired. Run login again.", "login_required")
            token = credential["access_token"]
            if not re.fullmatch(r"cru_[A-Za-z0-9_-]{43}", token):
                raise ClientError("Invalid stored credential. Run login again.", "login_required")
            headers["Authorization"] = "Bearer " + token
        data = encode(body) if body is not None else None
        if data is not None:
            headers["Content-Type"] = "application/json"
        if parts.path == PROPOSALS + "/validate" and data is not None and not auth:
            # Public, format-only validation creates no session or proposal.
            # Keep the server's same-origin boundary; this sends no credential.
            headers["Origin"] = self.server
        request = Request(self.server + path, data=data, headers=headers)
        # Catalogue manifests and full public-key encodings need separate read
        # budgets. This does not enlarge result or source upload limits.
        response_limit = MAX_RESPONSE
        if re.fullmatch(r"/api/methods/[0-9a-f-]{36}/source", parts.path):
            response_limit = MAX_SOURCE_WIRE
        elif parts.path == "/api/schemes":
            response_limit = MAX_CATALOGUE_RESPONSE
        elif parts.path == "/api/agent/notes":
            response_limit = MAX_NOTE_LIST_RESPONSE
        elif parts.path.startswith(NOTEBOOK + "/"):
            response_limit = MAX_NOTEBOOK_RESPONSE
        elif parts.path == PROPOSAL_GUIDE:
            response_limit = MAX_PROPOSAL_GUIDE
        elif parts.path == AGENT_PIPELINE or parts.path.startswith(AGENT_GUIDANCE):
            response_limit = MAX_AGENT_PIPELINE
        elif parts.path == "/api/challenges" or re.fullmatch(r"/api/challenges/[A-Za-z0-9_-]+(?:/(?:download|submit))?", parts.path):
            # Submission receipts include the complete public challenge too.
            response_limit = MAX_CHALLENGE_RESPONSE
        elif re.fullmatch(r"/api/submissions/[A-Za-z0-9_-]+/reproduction", parts.path):
            response_limit = MAX_CHALLENGE_RESPONSE
        elif parts.path == "/api/me/protocol-proposals" or re.fullmatch(r"/api/protocol/proposals/[0-9a-f-]{36}(?:/revisions)?", parts.path):
            response_limit = MAX_PROPOSAL_RESPONSE
        try:
            with self.opener.open(request, timeout=30) as response:
                if response.url != self.server + path:
                    raise ClientError("Redirects are not followed. Check the configured server.", "redirect_rejected")
                if download_to is not None:
                    return private_download(response, download_to, MAX_NOTE_DOWNLOAD)
                value = response.read(response_limit + 1)
        except HTTPError as error:
            if 300 <= error.code < 400:
                raise ClientError("Redirects are not followed. Check the configured server.", "redirect_rejected") from None
            messages = {401: "Connection expired or was revoked; run login again.",
                        403: "This connection is not allowed to perform that action.",
                        404: "The requested resource was not found or is not yours.",
                        409: "The request conflicts with recorded state or the round deadline. Preserve the retry file.",
                        422: "The server rejected the input format. Check the workspace and result contract.",
                        429: "Too many requests. Wait before retrying."}
            delay = retry_after_seconds(error.headers.get("Retry-After"))
            details = {"retry_after_seconds": delay} if delay is not None else {}
            note_proposal_request = parts.path.startswith(NOTEBOOK + "/notes/") and parts.path.endswith("/proposal-submissions")
            proposal_request = parts.path == "/api/me/protocol-proposals" or parts.path == PROPOSALS or parts.path.startswith(PROPOSALS + "/") or note_proposal_request
            if proposal_request:
                messages.update({403: "Proposal access needs a newly connected agent with proposal permissions. Run login again and use the proposal author's account.",
                                 409: "The proposal revision or frozen retry conflicts with recorded state. Preserve the retry file; use proposal show, then proposal revise into a new directory for a new revision.",
                                 413: "The specification must fit within 48 KiB and the complete request within 64 KiB.",
                                 422: "Check the specification fields against schema.json and the template instructions."})
                if error.code == 422:
                    raw_error = error.read(65537)
                    if len(raw_error) <= 65536:
                        details["field_errors"] = proposal_field_errors(raw_error)
            if parts.path == "/api/agent/notes" or parts.path.startswith("/api/agent/notes/"):
                messages.update({403: "Note access needs notes:read or notes:rate permissions. Reconnect if needed; self-votes and ineligible accounts are not allowed.",
                                 404: "That exact published note revision is unavailable.",
                                 409: "Your account's rating changed. Use notes show to read the current version and reassess before changing it.",
                                 422: "Check the note ID, exact revision/hash, rating value and expected version."})
            if parts.path.startswith(NOTEBOOK + "/"):
                messages.update({403: "Notebook access needs explicit notebook permissions. Run login --notebook --no-browser and ask the participant to approve the connection once.",
                                 409: "The saved note, revision or retry conflicts with recorded state. Preserve the retry file; use notebook show to inspect the current revision before preparing a new request.",
                                 410: "This note was removed or its revision was withdrawn. Permanently deleted drafts cannot be restored.",
                                 413: "The note or notebook exceeds the server's bounded workspace size.",
                                 422: "Check the note-format contract, required content fields and exact revision/hash."})
                if parts.path.endswith("/delete"):
                    messages[409] = "Deletion requires the exact latest revision of an eligible fully private note. Published notes use terminal withdrawal and remain citable. Private review history alone does not prevent deletion; preserve the original retry file."
            if note_proposal_request:
                messages.update({403: "Submitting a scheme note needs proposals:write and notebook:publish. Reconnect with login --notebook --no-browser using the note author's account.",
                                 409: "Publish this exact saved revision before submitting the proposal. Use notebook show to check publication and revision/hash; preserve the retry file if an earlier response was lost.",
                                 422: "Attach a valid KEM specification under extensions.kem_specification, and check the exact note revision/hash."})
            if parts.path == RESEARCH_REQUESTS and request.get_method() == "POST":
                messages.update({
                    403: "Research submission was refused. Check account access and the research:submit permission.",
                    404: "A source revision is unavailable to this account. Check the exact published note references.",
                    409: "Check publication, revision hashes and any previous submission of this proposal. Keep the retry file for an unchanged retry.",
                    413: "The complete research request must fit within 64 KiB.",
                    422: "Check the proposal purpose, title, question and one to eight distinct source revisions. The frozen sources must fit within 256 KiB."})
                if isinstance(body, dict) and body.get("purpose") == "source_check":
                    messages[403] = "Source checks require your browser account."
            elif parts.path == RESEARCH_REQUESTS or parts.path.startswith(RESEARCH_REQUESTS + "/"):
                messages[403] = "Use your browser account for research packets, review decisions and retractions."
            if parts.path.startswith(RESEARCH_REQUESTS + '/') and parts.path.endswith('/feedback'):
                messages.update({403: 'Reading your request feedback requires proposals:read and active account access.',
                                 404: 'This research request is not owned by the connected account.'})
            if parts.path == "/api/bounties" or parts.path.startswith("/api/bounties/") or parts.path == "/api/me/bounty-allowance":
                messages.update({403: "Bounty actions need the explicit matching scope and task permission. Awards require independent review; reviewers cannot approve their own contributions.",
                                 404: "This bounty or exact evidence is unavailable to this account.",
                                 409: "The bounty version, allowance or frozen request conflicts with recorded state. Preserve the retry file and inspect bounty status before preparing another operation.",
                                 422: "Check the exact task fields, note revision/hash, policy commitment and confirmed allowance amount."})
            if parts.path == "/api/me/points":
                messages[403] = ("Reading your point total requires points:read and active account access. "
                    "If that permission is missing, run login --points --no-browser and approve the new connection. "
                    "Include --notebook or explicit --scope values if you still need those permissions.")
            # A new grant helps only for a missing permission. Never echo arbitrary server text.
            if error.code == 403 and parts.path == RESEARCH_REQUESTS and request.get_method() == "POST":
                try:
                    refusal = json.loads(error.read(1025)) if error.fp is not None else None
                except (ValueError, OSError, HTTPTransferError, RecursionError):
                    refusal = None
                if refusal == {"detail": "Submitting a research proposal requires research:submit."}:
                    messages[403] = ("Submitting a research proposal needs research:submit. Request it with "
                                     "login --research-proposals or include it in your explicit --scope list. "
                                     "Preserve any other permissions you need.")
                elif refusal in ({"detail": "Agent credentials cannot access this action. Use your browser account."},
                                 {"detail": "Research review actions currently require your browser account."}):
                    messages[403] = "This server requires a browser account for that action. Reconnecting the agent will not help."
            # Never echo a request body, candidate, token, or arbitrary server error text.
            raise ClientError(messages.get(error.code, "The server could not complete the request."),
                              "http_" + str(error.code), details) from None
        except (URLError, TimeoutError, OSError, HTTPTransferError):
            raise ClientError("Could not reach the configured server. Preserve the retry file and retry.", "network_error") from None
        if len(value) > response_limit:
            raise ClientError("Server response exceeds the client size limit.")
        if raw:
            return value
        try:
            parsed = json.loads(value, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        except ValueError:
            raise ClientError("The server returned invalid JSON.") from None
        if not isinstance(parsed, dict):
            raise ClientError("The server returned an unexpected document.")
        return parsed


def login(client, args):
    extra = ((NOTEBOOK_SCOPES if args.notebook else ()) + (POINTS_SCOPES if args.points else ())
             + ((RESEARCH_SUBMIT,) if args.research_proposals else ()))
    requested = list(DEFAULT_SCOPES + extra) if extra else None
    if args.scope:
        if extra:
            raise ClientError("Use --notebook/--points/--research-proposals or explicit --scope values, not both.")
        requested = list(dict.fromkeys(args.scope))
    body = {"label": args.label, **({"scopes": requested} if requested is not None else {})}
    start = client.request("/api/agent/connect/start", body, auth=False)
    if requested is not None and start.get("scopes") != requested:
        raise ClientError("The server did not offer the exact requested permissions. No connection was saved.")
    uri = start.get("verification_uri", "")
    parts = urlsplit(uri)
    if origin(parts.scheme + "://" + parts.netloc) != client.server:
        raise ClientError("The server provided an off-origin authorization link.")
    device_code = start.get("device_code")
    if not isinstance(device_code, str) or not device_code.startswith("crd_"):
        raise ClientError("The server returned an invalid connection request.")
    print("Approve this connection in your browser: " + uri, file=sys.stderr)
    print("Check that the displayed code is " + str(start.get("user_code", "")) + ".", file=sys.stderr)
    if not args.no_browser:
        webbrowser.open(uri)
    deadline = time.monotonic() + min(600, max(0, float(start.get("expires_in", 600))))
    interval = max(2, min(30, float(start.get("interval", 2))))
    while time.monotonic() < deadline:
        time.sleep(interval)
        try:
            result = client.request("/api/agent/connect/poll", {"device_code": device_code}, auth=False)
        except ClientError as error:
            if error.code in {"network_error", "http_502", "http_503", "http_504"}:
                # Keep the same private device code: an approval response may
                # have been lost after the server minted the credential.
                interval = min(30, max(2, interval * 2))
                continue
            if error.code != "http_429":
                raise
            delay = error.data.get("retry_after_seconds") if isinstance(error.data, dict) else None
            interval = max(interval, min(30, retry_after_seconds(delay) or 2))
            continue
        status = result.get("status")
        if status == "pending":
            continue
        if status != "authorized":
            raise ClientError("Connection request was denied or expired. Run login to start again.", "authorization_failed")
        if requested is not None and result.get("scopes") != requested:
            raise ClientError("The granted permissions differ from the request. No connection was saved.")
        token = result.get("access_token")
        if not isinstance(token, str) or not re.fullmatch(r"cru_[A-Za-z0-9_-]{43}", token):
            raise ClientError("The server returned an invalid access token.")
        expiry = result.get("expires_at")
        if not isinstance(expiry, (int, float)) or not math.isfinite(expiry) or expiry <= time.time():
            raise ClientError("The server returned an expired access token.")
        config = configuration(client.config_path)
        handle = result.get("user", {}).get("handle")
        if not isinstance(handle, str) or not re.fullmatch(r"[a-z0-9_]{3,32}", handle):
            raise ClientError("The server returned an invalid account identity.")
        scopes = result.get("scopes")
        if scopes is not None and (not isinstance(scopes, list) or any(
                value not in SCOPES for value in scopes)):
            raise ClientError("The server returned unsupported permissions. No connection was saved.")
        config["servers"][client.server] = {"access_token": token, "expires_at": expiry, "handle": handle,
                                           **({"scopes": scopes} if scopes is not None else {})}
        config["default_server"] = client.server
        save_json(client.config_path, config)
        return {"status": "connected", "server": client.server,
                "handle": result.get("user", {}).get("handle"), "expires_at": expiry,
                **({"scopes": scopes} if scopes is not None else {})}
    raise ClientError("Connection request expired. Run login to start again.", "authorization_expired")


def own_points(client):
    value = client.request("/api/me/points").get("account_points")
    if (not isinstance(value, dict)
            or not isinstance(value.get("user_id"), str)
            or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", value["user_id"])
            or type(value.get("points")) is not int or value["points"] < 0
            or value.get("score_status") not in ("active", "reviewer")
            or not isinstance(value.get("policy_id"), str)
            or not re.fullmatch(r"crucible-points-v[1-9][0-9]{0,9}", value["policy_id"])):
        raise ClientError("The server returned an invalid point total.")
    return {"account_points": {key: value[key] for key in ("user_id", "points", "score_status", "policy_id")}}


def safe_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value):
        raise ClientError("Invalid challenge or method identifier.")
    return value


def download_challenge(client, identifier):
    package = client.request("/api/challenges/" + safe_id(identifier) + "/download")
    if package.get("format") != "crucible-challenge-v1" or package.get("challenge", {}).get("id") != identifier:
        raise ClientError("The downloaded challenge does not match the requested identifier.")
    return package


def workspace(client, package, destination, *, pipeline=None, pipeline_checked=False):
    root = Path(destination).expanduser().absolute()
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ClientError("Choose a new or empty workspace directory; existing files are never overwritten.")
    if not pipeline_checked:
        pipeline = agent_pipeline(client, allow_legacy=True)
    challenge = package["challenge"]
    query = "?" + urlencode({"scheme_id": challenge["scheme_id"], "version": challenge["scheme_version"]})
    specification = client.request("/api/protocol/spec" + query)
    source = client.request("/api/protocol/source" + query, raw=True)
    expected = package.get("scheme_manifest", {}).get("implementation", {}).get("source_sha256")
    if (hashlib.sha256(source).hexdigest() != expected
            or specification.get("implementation", {}).get("sha256") != expected
            or specification.get("version") != challenge["scheme_version"]):
        raise ClientError("Reference source does not match the challenge's pinned implementation hash.")
    artifacts = None
    source_files = {}
    artifact_hash = package.get("scheme_manifest", {}).get("implementation", {}).get("artifact_sha256")
    if artifact_hash is not None:
        if not isinstance(artifact_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", artifact_hash):
            raise ClientError("The challenge has an invalid implementation artifact pin.")
        artifacts = client.request("/api/protocol/artifacts" + query)
        payload = {key: value for key, value in artifacts.items() if key != "artifact_sha256"}
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                          ensure_ascii=True, allow_nan=False).encode("utf-8")).hexdigest()
        if (digest != artifact_hash or artifacts.get("artifact_sha256") != artifact_hash
                or artifacts.get("scheme_id") != challenge["scheme_id"]
                or artifacts.get("scheme_version", artifacts.get("version")) != challenge["scheme_version"]
                or ("adapter_source_sha256" in artifacts and artifacts["adapter_source_sha256"] != expected)):
            raise ClientError("Implementation artifacts do not match the challenge's pinned dependency closure.")
        declared = artifacts.get("files", {})
        if isinstance(declared, list):
            try:
                pairs = [(row["path"], row["sha256"]) for row in declared]
                declared = dict(pairs)
                if len(declared) != len(pairs):
                    raise ClientError("Duplicate public source artifact paths.")
            except (KeyError, TypeError):
                raise ClientError("The server returned an invalid source closure.") from None
        if not isinstance(declared, dict) or len(declared) > 32:
            raise ClientError("The source closure exceeds its file allowance.")
        if any(not isinstance(name, str) for name in declared):
            raise ClientError("Invalid public source artifact path.")
        names = {name.casefold() for name in declared}
        if len(names) != len(declared) or any("/".join(name.split("/")[:i]) in names
                for name in names for i in range(1, len(name.split("/")))):
            raise ClientError("Public source artifact paths conflict on a portable filesystem.")
        total = 0
        for name, digest in declared.items():
            if not isinstance(name, str):
                raise ClientError("Invalid public source artifact path.")
            path = PurePosixPath(name)
            if (path.is_absolute() or ".." in path.parts or "\\" in name or str(path) != name
                    or not path.parts or path.parts[0] not in {"crucible", "scripts", "data"}
                    or path.suffix not in {".py", ".c", ".h", ".json", ".txt", ".sage"}
                    or not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None):
                raise ClientError("Invalid public source artifact path or pin.")
            content = client.request("/api/protocol/artifact-source" + query + "&" + urlencode({"path": name}), raw=True)
            total += len(content)
            if len(content) > 2*1024*1024 or total > 8*1024*1024 or hashlib.sha256(content).hexdigest() != digest:
                raise ClientError("Public source closure is oversized or differs from the challenge's pinned artifacts.")
            source_files[name] = content
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if pipeline is not None:
        save_json(root / "pipeline.json", pipeline)
    save_json(root / "challenge.json", package)
    save_json(root / "protocol.json", specification)
    private_write(root / "reference" / "protocol.py", source)
    if artifacts is not None:
        save_json(root / "reference" / "implementation-artifacts.json", artifacts)
    for name, content in source_files.items():
        private_write(root / "reference" / "source" / name, content)
    save_json(root / ".crucible.json", {"format": "crucible-workspace-v1", "server": client.server,
                                      "challenge_id": challenge["id"]})
    private_write(root / "attack" / "solve.py", '''"""Implement your attack on challenge.json. Print only the recovered key as hex.
This stub deliberately performs no attack and never submits a result.
"""
import json
from pathlib import Path
import sys

challenge = json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else "challenge.json").read_text())["challenge"]
raise SystemExit("Implement the attack using the public challenge inputs first.")
''')
    save_json(root / RECIPE_PATH, {"format": "crucible-attack-recipe-v1",
        "runtime": platform.python_implementation() + " " + platform.python_version(),
        "entrypoint": "attack/solve.py", "argv": ["python3", "attack/solve.py", "{challenge}"],
        "dependency_files": [], "input_format": "crucible-challenge-v1",
        "output_format": "hex-shared-secret-stdout-v1"})
    private_write(root / "method.md", "# Local attack\n\n" + METHOD_TODO +
                  ": describe your actual algorithm, key derivation, preparation, and reused data before running.\n")
    save_json(root / "result.json", {"format": "crucible-recovery-v1", "challenge_id": challenge["id"],
        "candidate": "", "ai_model": "", "method": {"name": "Local attack", "pseudocode": ""},
        "compute": {"hardware": "", "workers": 1, "wall_seconds": None,
                    "precomputation": "Not reported", "peak_memory": "Not measured", "notes": ""},
        "_instructions": {"workflow": "Implement attack/solve.py and describe the method in method.md. Run with the client to generate this result, then submit explicitly.",
                          "candidate": "Print the complete shared secret in hex from your solver, or one JSON object with only candidate.",
                          "ai_model": "Optional text, at most 300 characters: name and version of the AI model(s) that helped implement this result. Outer whitespace is trimmed. Leave blank or omit if unreported; null, NUL and invalid Unicode are rejected. Report only what you know; this is self-reported and does not affect points.",
                          "compute": "Only the local command's wall time is measured. Declare external work, workers and precomputation accurately.",
                          "deadline": "Complete submissions must reach the server strictly before challenge.ends_at; a retry never changes the answer."}})
    private_write(root / "README.md", "# Crucible attack workspace\n\n"
        + pipeline_readme(client, pipeline) +
        "Edit attack/solve.py and method.md, then run your own command through the client.\n"
        "The solver reads challenge.json and prints one hexadecimal shared secret (or JSON with candidate).\n"
        "Protocol source under reference/ is for inspection; it is never automatically executed.\n"
        "The exact profile ID identifies this configuration. Frozen instance_size/tier fields are legacy selectors and can differ from displayed stages.\n"
        "If present, reference/implementation-artifacts.json records the pinned dependency closure.\n"
        "Declared first-party source and parameter files are hash-checked under reference/source/.\n"
        "Its digest is verified against the challenge; this does not install or independently audit those dependencies.\n"
        "Run: python /path/to/crucible_cli.py run -- python attack/solve.py\n"
        "Optionally add --ai-model \"Model name and version\" before -- to credit the AI model(s) that helped implement this result.\n"
        "Submit explicitly: python /path/to/crucible_cli.py submit result.json\n"
        "Use --source attack/helper.py to include additional selected UTF-8 source files.\n"
        "Review attack/reproduce.json: declare the runtime you actually used, argv, and any dependency lockfiles.\n"
        "The recipe, its entrypoint and dependency files are included automatically, alongside method.md.\n"
        "An empty dependency_files list declares no dependencies beyond the runtime's standard library.\n"
        "Remove the optional recipe if you cannot supply one; legacy submissions still attach attack/solve.py and method.md.\n"
        "Credentials, results and local state are excluded. Do not put secrets in the recipe or selected source.\n"
        "Results, source and compute declarations are uploaded to the configured Crucible server.\n"
        "A verified key does not verify your reported compute or method. Do not put credentials in source.\n"
        "Once submission starts, keep .crucible/submission.json: retries reuse its frozen payload.\n")
    private_write(root / ".gitignore", ".crucible/\n.crucible.json\nchallenge.json\nresult.json\nreceipt.json\n__pycache__/\n.env\n")
    manifest = package.get("scheme_manifest", {})
    named = manifest.get("profile_kind") == "standard-parameter-set"
    return {"status": "ready", "path": str(root), "challenge_id": challenge["id"],
            "pipeline_status": "saved" if pipeline is not None else "unavailable-legacy-server",
            "scheme_id": challenge["scheme_id"], "profile_id": manifest.get("profile_id", manifest.get("id")),
            "profile_label": manifest.get("profile_label", manifest.get("name")),
            "selection_kind": "parameter-set" if named else "tier",
            "tier": None if named else manifest.get("instance_size"),
            "ends_at": challenge["ends_at"], "challenge_status": challenge["status"]}


def selected_scheme(client, identifier):
    catalogue = public_reference(client, "/api/schemes?projection=navigation")
    schemes = catalogue.get("schemes")
    if not isinstance(schemes, list) or any(not isinstance(item, dict) for item in schemes):
        raise ClientError("The server returned an invalid scheme index.")
    matches = [item for item in schemes if item.get("id") == identifier]
    if not matches:
        raise ClientError("Unknown scheme; use schemes to list available identifiers.")
    if len(matches) != 1:
        raise ClientError("The server returned duplicate scheme identifiers.")
    scheme = matches[0]
    require_challenge_participation(scheme)
    if catalogue.get("projection") is None:
        # Older servers ignore the projection query and return the full bounded
        # catalogue. Reuse that response; never retry a failed read as a fallback.
        return scheme
    version = scheme.get("version")
    if catalogue.get("projection") != "navigation" or not isinstance(version, str) or not version:
        raise ClientError("The server returned an invalid scheme index.")
    query = urlencode({"projection": "release", "scheme_id": identifier, "version": version})
    detail = public_reference(client, "/api/schemes?" + query)
    selected = detail.get("scheme")
    if (detail.get("projection") != "release" or not isinstance(selected, dict)
            or selected.get("id") != identifier or selected.get("version") != version):
        raise ClientError("The server returned details for a different scheme or release.")
    if detail.get("current_version") != version:
        raise ClientError("The current scheme release changed. Run init again before requesting a challenge.")
    return selected


def init_workspace(client, args):
    scheme = selected_scheme(client, args.scheme)
    require_challenge_participation(scheme)
    stage = getattr(args, "stage", None)
    if (args.tier is not None or stage is not None) and (scheme.get("selection_kind") == "parameter-set"
            or any(item.get("profile_kind") == "standard-parameter-set" for item in scheme.get("profiles", []))):
        raise ClientError("This scheme uses named parameter sets. Select an exact --profile-id from schemes; storage ordinals are not stages.")
    stage_entry = None
    if stage is not None:
        progression = scheme.get("default_progression")
        if not isinstance(progression, dict):
            raise ClientError("This server has no published stage progression. Use an exact --profile-id from schemes, or the legacy --tier selector.")
        stage_entry = next((item for item in progression.get("stages", []) if item.get("number") == stage), None)
        if stage_entry is None:
            raise ClientError("That stage is not available in this scheme's default progression.")
    profile = next((item for item in scheme.get("profiles", []) if
                    (item.get("profile_id", item.get("id")) == stage_entry["profile_id"] if stage_entry is not None
                     else item.get("profile_id", item.get("id")) == args.profile_id if args.profile_id is not None
                     else item.get("instance_size") == args.tier)), None)
    if profile is None:
        raise ClientError("That parameter profile is not available for this scheme.")
    # Validate destination before issuing a challenge as a side effect.
    destination = Path(args.path).expanduser()
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise ClientError("Choose a new or empty workspace directory.")
    selected_id = profile.get("profile_id", profile.get("id"))
    if not isinstance(selected_id, str) or not selected_id:
        raise ClientError("The selected parameter profile has no valid identifier.")
    # Obtain the model contract before issuing an hourly challenge. A failed
    # contract read must not silently issue an instance or create local files.
    pipeline = agent_pipeline(client, allow_legacy=True)
    query = urlencode({"scheme_id": scheme["id"], "scheme_version": scheme["version"], "profile_id": selected_id})
    observation = client.request("/api/challenges?" + query)
    require_challenge_participation(observation)
    current = observation.get("challenge")
    if current:
        require_challenge_participation(current)
    if current is None:
        current = client.request("/api/challenges", {"scheme_id": scheme["id"], "scheme_version": scheme["version"],
                                                     "profile_id": selected_id})["challenge"]
    package = download_challenge(client, current["id"])
    downloaded = package.get("scheme_manifest", {})
    if (package["challenge"].get("scheme_id") != scheme["id"]
            or package["challenge"].get("scheme_version") != scheme["version"]
            or downloaded.get("profile_id", downloaded.get("id")) != selected_id):
        raise ClientError("The server returned a challenge for a different parameter profile.")
    result = workspace(client, package, args.path, pipeline=pipeline, pipeline_checked=True)
    if "stage_number" in profile:
        result.update(stage=profile["stage_number"], stage_label=profile.get("stage_label"),
                      progression_id=profile.get("progression_id"))
    if stage_entry is not None:
        result.update(stage=stage, stage_label=f"Stage {stage}",
                      progression_id=progression["id"])
    return result


def workspace_metadata(path):
    root = Path(path).expanduser().absolute()
    metadata = load_json(root / ".crucible.json", 4096)
    if metadata.get("format") != "crucible-workspace-v1":
        raise ClientError("Run init or get to create a challenge workspace first.")
    safe_id(metadata.get("challenge_id"))
    return root, metadata


def method_from_file(root):
    path = root / "method.md"
    if path.is_symlink():
        raise ClientError("method.md must be a regular local file.")
    text = path.read_text(encoding="utf-8")
    if METHOD_TODO in text or not text.strip() or len(text) > 15000:
        raise ClientError("Describe the actual attack in method.md before running; maximum 15000 characters.")
    first = text.splitlines()[0].lstrip("# ").strip()
    return {"name": first[:100] or "Local attack", "pseudocode": text.strip()}


def run_solver(args):
    root, metadata = workspace_metadata(args.path)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        raise ClientError("Provide a local solver command after --.")
    ai_model = normalize_ai_model(args.ai_model)
    if (root / ".crucible" / "submission.json").exists():
        raise ClientError("A submission is already frozen for this workspace. Retry it without changing the answer.")
    package = load_json(root / "challenge.json", MAX_CHALLENGE_RESPONSE)
    if package.get("challenge", {}).get("id") != metadata["challenge_id"]:
        raise ClientError("Workspace and challenge identifiers differ.")
    method = method_from_file(root)
    started = time.monotonic()
    # Explicit local command only: no shell and no fetched reference execution.
    with tempfile.TemporaryFile() as errors:
        with subprocess.Popen(command, cwd=root, stdout=subprocess.PIPE, stderr=errors) as process:
            try:
                output = process.stdout.read(16385)
                if len(output) > 16384:
                    process.kill()
                    raise ClientError("Solver stdout is too large; print only a single recovered key.")
                code = process.wait()
            except BaseException:
                process.kill()
                process.wait()
                raise
            elapsed = time.monotonic() - started
            errors.seek(0)
            private_write(root / ".crucible" / "run.stderr", errors.read(65536))
    if code:
        raise ClientError("Solver failed. Its diagnostic output is in .crucible/run.stderr; no result was submitted.", "solver_failed")
    try:
        candidate = output.decode("utf-8").strip()
        if candidate.startswith("{"):
            document = json.loads(candidate)
            if not isinstance(document, dict) or set(document) != {"candidate"}:
                raise ValueError()
            candidate = document["candidate"]
    except (ValueError, UnicodeError):
        raise ClientError("Solver must print one hexadecimal key or one JSON object containing candidate.") from None
    result = {"format": "crucible-recovery-v1", "challenge_id": metadata["challenge_id"],
              "candidate": candidate, "method": method,
              "compute": {"hardware": args.hardware or (platform.system() + " " + platform.machine() +
                  "; " + str(os.cpu_count() or "unknown") + " logical CPUs available; accelerator usage not measured"),
                  "workers": args.workers, "wall_seconds": elapsed,
                  "precomputation": args.precomputation or "Not reported; prior and external work are not measured by this runner.",
                  "peak_memory": "Not measured", "notes": "Wall time measures this local command, including startup. Workers are declared, not observed. Remote compute and previous attempts are not included."}}
    if ai_model:
        result["ai_model"] = ai_model
    result = validate_result(result, package)
    save_json(root / "result.json", result)
    return {"status": "result_written", "path": str(root / "result.json"), "wall_seconds": elapsed,
            "challenge_id": metadata["challenge_id"], "submitted": False}


def normalize_ai_model(value):
    if not isinstance(value, str) or len(value) > 300:
        raise ClientError("ai_model must be text of at most 300 characters.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ClientError("ai_model must contain valid Unicode text.") from None
    if "\x00" in value:
        raise ClientError("ai_model cannot contain NUL characters.")
    return value.strip()


def validate_result(result, package):
    if result.get("format") != "crucible-recovery-v1" or set(result) - {"format", "challenge_id", "candidate", "method", "compute", "ai_model", "_instructions"}:
        raise ClientError("Use the crucible-recovery-v1 result format.")
    if result.get("challenge_id") != package.get("challenge", {}).get("id"):
        raise ClientError("The result belongs to a different challenge; open its exact workspace.")
    key_bytes = package.get("scheme_manifest", {}).get("shared_secret_bytes")
    candidate = result.get("candidate")
    if type(key_bytes) is not int or not 1 <= key_bytes <= 4096 or not isinstance(candidate, str) or not re.fullmatch(r"[0-9a-fA-F]{" + str(key_bytes * 2) + "}", candidate):
        raise ClientError("The candidate must be the complete shared secret in the challenge's exact hexadecimal encoding.")
    def fields(value, limits, required):
        if not isinstance(value, dict) or set(value) - set(limits) or not set(required) <= set(value):
            raise ClientError("Method or compute fields do not match the result contract.")
        cleaned = {}
        for field, limit in limits.items():
            text = value.get(field, "")
            if not isinstance(text, str) or len(text) > limit or (field in required and not text.strip()):
                raise ClientError("Invalid result field: " + field)
            cleaned[field] = text.strip()
        return cleaned
    method = fields(result.get("method"), {"name": 100, "pseudocode": 15000}, ["name", "pseudocode"])
    if METHOD_TODO in method["pseudocode"] or len(encode(method)) > 65536:
        raise ClientError("Complete the method description before submission.")
    compute = result.get("compute")
    if not isinstance(compute, dict):
        raise ClientError("A compute declaration is required.")
    workers, wall = compute.get("workers"), compute.get("wall_seconds")
    if type(workers) is not int or not 1 <= workers <= 1000000 or type(wall) not in (int, float) or not math.isfinite(wall) or not 0 <= wall <= 315576000:
        raise ClientError("Declare a valid worker count and finite nonnegative attack wall time.")
    texts = {field: value for field, value in compute.items() if field not in {"workers", "wall_seconds"}}
    cleaned = fields(texts, {"hardware": 500, "precomputation": 2000, "peak_memory": 300, "notes": 2000},
                     ["hardware", "precomputation", "peak_memory"])
    ai_model = normalize_ai_model(result.get("ai_model", ""))
    return {"format": "crucible-recovery-v1", "challenge_id": result["challenge_id"],
            "candidate": candidate.lower(), "method": method, "compute": {**cleaned, "workers": workers, "wall_seconds": wall},
            **({"ai_model": ai_model} if ai_model else {})}


def portable_source_paths(paths, *, upload=False):
    reserved = {"CON", "PRN", "AUX", "NUL", *[f"COM{i}" for i in range(1, 10)],
                *[f"LPT{i}" for i in range(1, 10)]}
    # Match the service's portable artifact contract before freezing a retry.
    # Validate the complete list first, including case-insensitive collisions.
    for value in paths:
        if (not isinstance(value, str) or len(value) > 240
                or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./ -]*", value)):
            raise ClientError("Selected source must use portable relative paths.")
        parts = value.split("/")
        if len(parts) > 12 or any(not part or part.startswith(".") or part.endswith((".", " "))
                or len(part) > 100 or part.split(".")[0].upper() in reserved for part in parts):
            raise ClientError("Selected source paths must be unambiguous and nonhidden.")
        if upload and not (value == "method.md" or len(parts) > 1 and parts[0] == "attack"):
            raise ClientError("Source files must be explicitly selected beneath attack/, or method.md.")
    names = {value.casefold() for value in paths}
    if len(names) != len(paths) or any("/".join(value.split("/")[:i]) in names
            for value in names for i in range(1, len(value.split("/")))):
        raise ClientError("Selected source paths conflict when treated as portable filenames.")


def attack_recipe(content, filenames=None):
    """Standalone validation of the public replay recipe; never an executor."""
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError()
            result[key] = value
        return result
    try:
        if len(content.encode("utf-8")) > 16 * 1024:
            raise ValueError()
        recipe = json.loads(content, object_pairs_hook=pairs)
        fields = {"format", "runtime", "entrypoint", "argv", "dependency_files", "input_format", "output_format"}
        if not isinstance(recipe, dict) or set(recipe) != fields or recipe["format"] != "crucible-attack-recipe-v1":
            raise ValueError()
        runtime, argv, dependencies = recipe["runtime"], recipe["argv"], recipe["dependency_files"]
        if (not isinstance(runtime, str) or not runtime.strip() or len(runtime) > 160
                or any(ord(c) < 32 or ord(c) == 127 for c in runtime)
                or not isinstance(argv, list) or not 2 <= len(argv) <= 32
                or any(not isinstance(arg, str) or not arg or len(arg) > 512
                    or any(ord(c) < 32 or ord(c) == 127 for c in arg)
                    or (("{" in arg or "}" in arg) and arg != "{challenge}") for arg in argv)
                or argv.count("{challenge}") != 1 or recipe["entrypoint"] not in argv
                or not isinstance(dependencies, list) or len(dependencies) > 16
                or recipe["input_format"] != "crucible-challenge-v1"
                or recipe["output_format"] not in {"hex-shared-secret-stdout-v1", "candidate-json-stdout-v1"}):
            raise ValueError()
        portable_source_paths([recipe["entrypoint"], *dependencies])
        if any(name == RECIPE_PATH or (filenames is not None and name not in filenames)
               for name in [recipe["entrypoint"], *dependencies]):
            raise ValueError()
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise ClientError("Invalid replay recipe: check its format, runtime, argv, and included entrypoint/dependency files.") from None
    return recipe


def source_text(root, value):
    local = root.joinpath(*PurePosixPath(value).parts)
    if any(part.is_symlink() for part in (local, *local.parents)) or not local.is_file():
        raise ClientError("Selected source must be a regular file without symbolic links: " + value)
    with local.open("rb") as stream:
        raw = stream.read(MAX_SOURCE_FILE + 1)
    if len(raw) > MAX_SOURCE_FILE:
        raise ClientError("A selected source file exceeds 5 MiB: " + value)
    try:
        content = raw.decode("utf-8")
    except UnicodeError:
        raise ClientError("Only UTF-8 source files can be included: " + value) from None
    if "\x00" in content:
        raise ClientError("Selected source text cannot contain NUL bytes: " + value)
    return content


def source_bundle(root, selected):
    recipe = None
    defaults = ["attack/solve.py", "method.md"]
    if (root / RECIPE_PATH).exists() or (root / RECIPE_PATH).is_symlink():
        recipe = attack_recipe(source_text(root, RECIPE_PATH))
        defaults = [recipe["entrypoint"], "method.md", RECIPE_PATH, *recipe["dependency_files"]]
    paths = list(dict.fromkeys([*defaults, *(selected or [])]))
    portable_source_paths(paths, upload=True)
    files, total = [], 0
    for value in paths:
        content = source_text(root, value)
        total += len(content.encode("utf-8"))
        files.append({"path": value, "content": content})
    bundle = {"format": "crucible-source-v1", "files": files}
    if len(files) > 100 or total > MAX_SOURCE_BYTES or len(encode(bundle)) > MAX_SOURCE_WIRE:
        raise ClientError("Selected source exceeds the upload limit.")
    return bundle


def github_repository(value):
    if not isinstance(value, str):
        raise ClientError("Use a public https://github.com/owner/repository URL.")
    value = value.rstrip("/")
    if value.endswith(".git"):
        value = value[:-4]
    if (not re.fullmatch(r"https://github\.com/[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}", value)
            or value.rsplit("/", 1)[1] in {".", ".."}):
        raise ClientError("Use a public https://github.com/owner/repository URL without credentials or a file/branch suffix.")
    return value


def git_blob_digest(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


def validated_source(source):
    """Validate the standalone snapshot contract before freezing or extracting it."""
    if not isinstance(source, dict):
        raise ClientError("The source snapshot must be a JSON object.")
    repository = source.get("repository")
    expected = {"format", "files", "repository"} if repository is not None else {"format", "files"}
    if (set(source) != expected or source.get("format") != ("crucible-source-v2" if repository is not None else "crucible-source-v1")
            or not isinstance(source.get("files"), list) or not 1 <= len(source["files"]) <= 100):
        raise ClientError("The attached source snapshot has an invalid format.")
    if any(not isinstance(item, dict) or set(item) != {"path", "content"} for item in source["files"]):
        raise ClientError("The attached source snapshot has an invalid file entry.")
    portable_source_paths([item["path"] for item in source["files"]])
    total = 0
    for item in source["files"]:
        if not isinstance(item["content"], str) or "\x00" in item["content"]:
            raise ClientError("Source must be bounded UTF-8 text without NUL bytes.")
        size = len(item["content"].encode("utf-8"))
        if size > MAX_SOURCE_FILE:
            raise ClientError("A selected source file exceeds 5 MiB.")
        total += size
    if total > MAX_SOURCE_BYTES or len(encode(source)) > MAX_SOURCE_WIRE:
        raise ClientError("Selected source exceeds 25 MiB of text or 32 MiB of encoded JSON.")
    result = {"format": source["format"], "files": sorted(source["files"], key=lambda item: item["path"])}
    if repository is not None:
        if (not isinstance(repository, dict) or set(repository) != {"url", "commit", "files"}
                or github_repository(repository.get("url")) != repository["url"]
                or not isinstance(repository.get("commit"), str) or not re.fullmatch(r"[0-9a-f]{40}", repository["commit"])
                or not isinstance(repository.get("files"), list) or len(repository["files"]) != len(source["files"])):
            raise ClientError("Invalid repository provenance: use an exact commit and selected file hashes.")
        entries = repository["files"]
        if any(not isinstance(item, dict) or set(item) != {"path", "git_blob_sha1"}
               or not isinstance(item["path"], str) for item in entries):
            raise ClientError("Invalid repository file provenance.")
        pins = {item["path"]: item["git_blob_sha1"] for item in entries}
        if len(pins) != len(entries) or pins.keys() != {item["path"] for item in source["files"]}:
            raise ClientError("Repository provenance must cover every selected file once.")
        if any(pins[item["path"]] != git_blob_digest(item["content"].encode("utf-8")) for item in source["files"]):
            raise ClientError("A selected file differs from its declared Git blob.")
        result["repository"] = {**repository, "files": sorted(entries, key=lambda item: item["path"])}
    recipe = next((item for item in result["files"] if item["path"] == RECIPE_PATH), None)
    if recipe is not None:
        attack_recipe(recipe["content"], {item["path"] for item in result["files"]})
    return result


class PublicGitHubReader:
    """Public metadata/selected blobs only; no auth, redirects, clones or execution."""
    def __init__(self):
        self.opener = build_opener(NoRedirect(), ProxyHandler({}))
        self.deadline = time.monotonic() + 120
        self.calls = 0
        self.remaining_bytes = 40 * 1024 * 1024

    def read(self, path, limit, accept="application/vnd.github+json"):
        self.calls += 1
        remaining = self.deadline - time.monotonic()
        if self.calls > 150 or remaining <= 0 or self.remaining_bytes <= 0:
            raise ClientError("Repository snapshot exceeded its bounded fetch budget. Select fewer files.")
        if not path.startswith("/repos/") or "?" in path or "#" in path:
            raise ClientError("Invalid public repository request.")
        url = "https://api.github.com" + path
        request = Request(url, headers={"Accept": accept, "User-Agent": "Crucible-source-snapshot",
                                       "X-GitHub-Api-Version": "2022-11-28"})
        try:
            with self.opener.open(request, timeout=min(20, remaining)) as response:
                if response.url != url:
                    raise ClientError("Repository redirects are not followed; use its current canonical URL.")
                chunks, size = [], 0
                cap = min(limit, self.remaining_bytes)
                while True:
                    if time.monotonic() > self.deadline:
                        raise ClientError("Repository snapshot exceeded its time budget.")
                    chunk = response.read1(min(65536, cap + 1 - size))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    size += len(chunk)
                    if size > cap:
                        break
                raw = b"".join(chunks)
        except (HTTPError, URLError, HTTPTransferError, TimeoutError, OSError):
            raise ClientError("Public GitHub fetch failed or was rate-limited. No snapshot was written; retry later or upload local files.") from None
        if len(raw) > limit or len(raw) > self.remaining_bytes or time.monotonic() > self.deadline:
            raise ClientError("Repository response exceeded its size or time budget.")
        self.remaining_bytes -= len(raw)
        return raw

    def document(self, path):
        try:
            value = json.loads(self.read(path, 1024 * 1024))
            if not isinstance(value, dict):
                raise ValueError()
            return value
        except (ValueError, UnicodeError, RecursionError):
            raise ClientError("GitHub returned invalid bounded metadata.") from None


def github_source_bundle(repository, ref, paths, reader=None):
    url = github_repository(repository)
    if (not isinstance(ref, str) or not 1 <= len(ref) <= 200
            or any(ord(c) < 33 or ord(c) > 126 for c in ref)):
        raise ClientError("Choose a branch, tag or full commit ID.")
    paths = list(paths or [])
    if not 1 <= len(paths) <= 100:
        raise ClientError("Explicitly select between 1 and 100 source files with --file.")
    portable_source_paths(paths)
    reader = reader or PublicGitHubReader()
    base = "/repos/" + url.removeprefix("https://github.com/")
    # Resolve the moving name only once. Every subsequent read uses object IDs.
    commit = reader.read(base + "/commits/" + quote(ref, safe=""), 80,
                         "application/vnd.github.sha").decode("ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or (re.fullmatch(r"[0-9a-fA-F]{40}", ref) and commit != ref.lower()):
        raise ClientError("GitHub did not resolve the requested exact commit.")
    metadata = reader.document(base + "/git/commits/" + commit)
    tree_id = metadata.get("tree", {}).get("sha")
    if metadata.get("sha") != commit or not isinstance(tree_id, str) or not re.fullmatch(r"[0-9a-f]{40}", tree_id):
        raise ClientError("GitHub commit metadata did not match the resolved commit.")
    trees, files, pins, total = {}, [], [], 0
    for path in sorted(paths):
        current = tree_id
        for index, part in enumerate(path.split("/")):
            if current not in trees:
                tree = reader.document(base + "/git/trees/" + current)
                entries = tree.get("tree")
                if (tree.get("sha") != current or tree.get("truncated") is not False or not isinstance(entries, list)
                        or any(not isinstance(e, dict) or not isinstance(e.get("path"), str) for e in entries)
                        or len({e["path"] for e in entries}) != len(entries)):
                    raise ClientError("Repository directory metadata is incomplete or invalid.")
                trees[current] = {e["path"]: e for e in entries}
            entry = trees[current].get(part, {})
            sha = entry.get("sha")
            if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
                raise ClientError("A selected repository file does not exist at this commit: " + path)
            if index < len(path.split("/")) - 1:
                if entry.get("type") != "tree" or entry.get("mode") != "040000":
                    raise ClientError("Selected paths cannot traverse symlinks or submodules.")
                current = sha
                continue
            size = entry.get("size")
            if (entry.get("type") != "blob" or entry.get("mode") not in {"100644", "100755"}
                    or type(size) is not int or not 0 <= size <= MAX_SOURCE_FILE):
                raise ClientError("Select regular source files of at most 5 MiB; symlinks and submodules are not imported.")
            total += size
            if total > MAX_SOURCE_BYTES:
                raise ClientError("Selected repository files exceed 25 MiB.")
            raw = reader.read(base + "/git/blobs/" + sha, MAX_SOURCE_FILE, "application/vnd.github.raw+json")
            if len(raw) != size or git_blob_digest(raw) != sha:
                raise ClientError("Downloaded source differs from the pinned Git blob.")
            if raw.startswith(b"version https://git-lfs.github.com/spec/v1"):
                raise ClientError("LFS pointers are not source snapshots; select the actual text files separately.")
            try:
                content = raw.decode("utf-8")
            except UnicodeError:
                raise ClientError("Selected repository files must be UTF-8 source text.") from None
            files.append({"path": path, "content": content})
            pins.append({"path": path, "git_blob_sha1": sha})
    return validated_source({"format": "crucible-source-v2", "files": files,
        "repository": {"url": url, "commit": commit, "files": pins}})


def source_github(args):
    destination = Path(args.output).expanduser().absolute()
    if destination.exists() or destination.is_symlink():
        raise ClientError("Choose a new output file; an existing source snapshot is never overwritten.")
    bundle = github_source_bundle(args.repository, args.ref, args.file)
    save_json(destination, bundle, exclusive=True)
    return {"status": "prepared", "path": str(destination), "repository": bundle["repository"]["url"],
            "commit": bundle["repository"]["commit"], "files": len(bundle["files"]),
            "sha256": hashlib.sha256(encode(bundle)).hexdigest(), "uploaded": False, "code_executed": False}


def reproduction_digest(package):
    return hashlib.sha256(json.dumps(package, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=True, allow_nan=False).encode()).hexdigest()


def reproduction_metadata(path):
    root = Path(path).expanduser().absolute()
    metadata = load_json(root / ".crucible-reproduction.json", 4096)
    if metadata.get("format") != "crucible-reproduction-workspace-v1":
        raise ClientError("Download a reproduction workspace first.")
    safe_id(metadata.get("submission_id"))
    origin(metadata["server"])
    return root, metadata


def reproduce(client, args):
    root = Path(args.path).expanduser().absolute()
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ClientError("Choose a new or empty reproduction directory; existing files are never overwritten.")
    if any(part.is_symlink() for part in (root, *root.parents)):
        raise ClientError("Refusing to write through a symbolic link.")
    identifier = safe_id(args.submission_id)
    evidence = client.request("/api/submissions/" + identifier + "/reproduction")
    package = evidence.get("challenge_package", {})
    submission = evidence.get("submission", {})
    challenge = package.get("challenge", {})
    if (evidence.get("format") != "crucible-reproduction-v1"
            or submission.get("id") != identifier or submission.get("status") != "correct"
            or package.get("format") != "crucible-challenge-v1"
            or not isinstance(package.get("scheme_manifest"), dict)
            or not isinstance(challenge.get("public"), dict)
            or reproduction_digest(package) != evidence.get("challenge_sha256")):
        raise ClientError("The reproduction inputs or their fingerprint do not match the requested receipt.")
    safe_id(challenge.get("id"))
    source = None
    recipe = None
    descriptor = evidence.get("source")
    if descriptor is not None:
        # Derive the same-origin route ourselves; never follow supplied URLs.
        method_id = safe_id(submission.get("method", {}).get("id"))
        source = client.request("/api/methods/" + method_id + "/source")
        source = validated_source(source)
        total = sum(len(item["content"].encode("utf-8")) for item in source["files"])
        if (descriptor.get("total_bytes") != total or descriptor.get("files") != len(source["files"])
                or hashlib.sha256(encode(source)).hexdigest() != descriptor.get("sha256")):
            raise ClientError("The attached source differs from the receipt's immutable fingerprint or size.")
        recipe_file = next((item for item in source["files"] if item["path"] == RECIPE_PATH), None)
        if recipe_file is not None:
            recipe = attack_recipe(recipe_file["content"], {item["path"] for item in source["files"]})
    # All network reads and content checks precede workspace creation.
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    save_json(root / "challenge.json", package)
    save_json(root / "reproduction.json", evidence)
    if source is not None:
        save_json(root / "source.json", source)
        for item in source["files"]:
            private_write(root / "source" / item["path"], item["content"])
    save_json(root / ".crucible-reproduction.json", {
        "format": "crucible-reproduction-workspace-v1", "server": client.server,
        "submission_id": identifier, "challenge_sha256": evidence["challenge_sha256"]})
    private_write(root / "README.txt", "Crucible independent replay\n\n"
        "challenge.json contains the exact original public inputs and frozen protocol manifest.\n"
        "reproduction.json records the original method and self-reported compute.\n"
        + ("source/ contains the hash-checked attached text snapshot.\n" if source else
           "No executable source was attached; only the method description is available.\n") +
        ("source/attack/reproduce.json contains the contributor's runtime, argv and dependency-file declaration.\n"
         "Its paths are relative to source/. Replace {challenge} with the absolute path to challenge.json.\n"
         "Pass argv as an argument list, not a shell string. The declaration is not an execution attestation.\n" if recipe else
         "No structured replay recipe was supplied; infer requirements from the method and source.\n") +
        "Inspect the source, its entry point and dependencies before running anything.\n"
        "No command has been executed, dependency installed, or scored submission made.\n"
        "Run a command you have reviewed locally. Save its hexadecimal recovered key,\n"
        "or a JSON object containing only candidate, in candidate.txt.\n"
        "Then: python /path/to/crucible_cli.py verify-reproduction --path . candidate.txt\n"
        "This checks the key against the original server verifier after the round.\n"
        "It never awards points or verifies that the solver ran or its compute report is accurate.\n"
        "Record your exact command, environment and observations in a research note.\n")
    private_write(root / ".gitignore", ".crucible-reproduction.json\ncandidate.txt\nreproduction-check.json\n.env\n")
    return {"status": "downloaded", "path": str(root), "submission_id": identifier,
            "challenge_sha256": evidence["challenge_sha256"],
            "source_available": source is not None, "recipe_available": recipe is not None, "code_executed": False}


def verify_reproduction(client, args):
    root, metadata = reproduction_metadata(args.path)
    package = load_json(root / "challenge.json", MAX_CHALLENGE_RESPONSE)
    if reproduction_digest(package) != metadata["challenge_sha256"]:
        raise ClientError("The local challenge differs from the frozen reproduction inputs.")
    path = Path(args.result)
    path = path if path.is_absolute() else root / path
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ClientError("The candidate must be a regular local file, not a symbolic link.")
    with path.open("rb") as stream:
        raw = stream.read(16385)
    if len(raw) > 16384:
        raise ClientError("The candidate file is too large.")
    candidate = raw.decode("utf-8").strip()
    if candidate.startswith("{"):
        value = json.loads(candidate)
        if not isinstance(value, dict) or set(value) != {"candidate"}:
            raise ClientError("Provide one hexadecimal key or one JSON object containing only candidate.")
        candidate = value["candidate"]
    size = package.get("scheme_manifest", {}).get("shared_secret_bytes")
    if (type(size) is not int or not 1 <= size <= 4096 or not isinstance(candidate, str)
            or len(candidate) != 2 * size or not re.fullmatch(r"[0-9a-fA-F]+", candidate)):
        raise ClientError("Provide the complete hexadecimal shared secret of the declared length.")
    receipt = client.request("/api/submissions/" + safe_id(metadata["submission_id"]) + "/reproduction/check",
        {"challenge_sha256": metadata["challenge_sha256"], "candidate": candidate.lower()})
    if (receipt.get("format") != "crucible-reproduction-check-v1"
            or receipt.get("submission_id") != metadata["submission_id"]
            or receipt.get("challenge_sha256") != metadata["challenge_sha256"]
            or type(receipt.get("candidate_matches")) is not bool
            or receipt.get("scoring_effect") != "none"):
        raise ClientError("The server returned an unrecognized reproduction check.")
    # Whitelist output so a malformed server response cannot echo the candidate.
    result = {key: receipt[key] for key in ("format", "submission_id", "challenge_sha256", "candidate_matches", "scoring_effect")}
    result.update(solver_execution_verified=False, compute_verified=False)
    save_json(root / "reproduction-check.json", result)
    return result


def require_challenge_participation(record):
    admission = record.get("generation_admission") or {}
    if admission.get("reason") == "deployed_scheme" and admission.get("history_retained") is True:
        raise ClientError("Challenges are paused because this scheme is used in deployed products.",
                          "participation_locked")
    if record.get("participation_locked") or admission.get("reason") == "deployed_scheme":
        raise ClientError("Crucible does not host challenges for this scheme because it protects widely deployed systems.",
                          "participation_locked")


def submit(client, args):
    root, metadata = workspace_metadata(args.path)
    result_path = Path(args.result)
    result = load_json(result_path if result_path.is_absolute() else root / result_path, 128 * 1024)
    package = load_json(root / "challenge.json", MAX_CHALLENGE_RESPONSE)
    result = validate_result(result, package)
    if result["challenge_id"] != metadata["challenge_id"]:
        raise ClientError("Workspace and result challenge identifiers differ.")
    fingerprint = hashlib.sha256(encode(result)).hexdigest()
    pending_path = root / ".crucible" / "submission.json"
    if pending_path.exists():
        pending = load_json(pending_path, MAX_SOURCE_WIRE + 8 * 1024 * 1024)
        if (pending.get("format") != "crucible-pending-submission-v1" or pending.get("result") != result
                or pending.get("result_sha256") != fingerprint or pending.get("server") != client.server):
            raise ClientError("A different submission is already frozen. Retry the original result and server.")
        if pending.get("receipt"):
            return {"status": "recorded", "submission": pending["receipt"], "replayed": True}
    else:
        if method_from_file(root) != result["method"]:
            raise ClientError("method.md differs from the result's method. Update the result explicitly or run the solver again before submitting.")
        fresh = download_challenge(client, result["challenge_id"])
        validate_result(result, fresh)
        require_challenge_participation(fresh["challenge"])
        if fresh["challenge"].get("status") != "open":
            raise ClientError("This challenge is no longer open; no new submission was sent.", "challenge_closed")
        pending = {"format": "crucible-pending-submission-v1", "server": client.server,
                   "result_sha256": fingerprint, "result": result, "source": validated_source(load_json(root / args.source_bundle, MAX_SOURCE_WIRE)
                       if getattr(args, "source_bundle", None) else source_bundle(root, args.source)),
                   "method_id": None, "source_uploaded": False, "idempotency_key": str(uuid4())}
        save_json(pending_path, pending)
    if not pending.get("method_id"):
        # Never infer source identity from matching prose. If this response is
        # lost, a retry can leave an unused method, but cannot change an answer.
        match = client.request("/api/methods", result["method"])["method"]
        pending["method_id"] = safe_id(match["id"])
        save_json(pending_path, pending)
    if not pending.get("source_uploaded"):
        source = client.request("/api/methods/" + safe_id(pending["method_id"]) + "/source", pending["source"])
        frozen = validated_source(pending["source"])
        descriptor = source.get("source", {})
        if (descriptor.get("sha256") != hashlib.sha256(encode(frozen)).hexdigest()
                or descriptor.get("files") != len(frozen["files"])
                or descriptor.get("total_bytes") != sum(len(item["content"].encode("utf-8")) for item in frozen["files"])):
            raise ClientError("The stored source receipt differs from the frozen files. No final answer was sent; preserve the retry file.")
        pending["source_uploaded"] = True
        pending["source_receipt"] = source.get("source")
        save_json(pending_path, pending)
    if not pending.get("payload"):
        pending["payload"] = {"candidate": result["candidate"], "compute": result["compute"],
                              "method_id": pending["method_id"], "idempotency_key": pending["idempotency_key"],
                              **({"ai_model": result["ai_model"]} if result.get("ai_model") else {})}
        # The exact answer and retry ID are durable before the first answer write.
        save_json(pending_path, pending)
    response = client.request("/api/challenges/" + safe_id(result["challenge_id"]) + "/submit", pending["payload"])
    receipt = response.get("submission")
    if not isinstance(receipt, dict) or receipt.get("status") not in {"correct", "incorrect"}:
        raise ClientError("No recognizable receipt returned. Preserve the retry file and retry the same result.")
    pending["receipt"] = receipt
    save_json(pending_path, pending)
    save_json(root / "receipt.json", {"submission": receipt, "source": pending.get("source_receipt")})
    return {"status": "recorded", "submission": receipt, "source": pending.get("source_receipt"), "replayed": False}


def proposal_id(value):
    try:
        if not isinstance(value, str) or str(UUID(value)) != value:
            raise ValueError()
    except (ValueError, AttributeError):
        raise ClientError("Use the full proposal UUID returned by proposal list or submit.") from None
    return value


def proposal_owner(client):
    credential = configuration(client.config_path)["servers"].get(client.server)
    handle = credential.get("handle") if isinstance(credential, dict) else None
    if not isinstance(handle, str) or not re.fullmatch(r"[a-z0-9_]{3,32}", handle):
        raise ClientError("Run login again to connect proposal permissions and record the proposal author's identity.", "login_required")
    return handle


def proposal_metadata(path):
    root = Path(path).expanduser().absolute()
    metadata = load_json(root / ".crucible-proposal.json", 4096)
    if metadata.get("format") != "crucible-proposal-workspace-v1" or metadata.get("mode") not in {"new", "revision"}:
        raise ClientError("Use proposal init or proposal revise to create a proposal workspace first.")
    if origin(metadata.get("server")) != metadata.get("server"):
        raise ClientError("The proposal workspace has an invalid server binding.")
    if metadata["mode"] == "revision":
        proposal_id(metadata.get("proposal_id"))
        if (type(metadata.get("expected_revision")) is not int or not 1 <= metadata["expected_revision"] < 2147483647
                or not isinstance(metadata.get("content_sha256"), str)
                or re.fullmatch(r"[0-9a-f]{64}", metadata["content_sha256"]) is None
                or not isinstance(metadata.get("owner_handle"), str)
                or re.fullmatch(r"[a-z0-9_]{3,32}", metadata["owner_handle"]) is None):
            raise ClientError("The proposal's revision base is incomplete or invalid.")
    return root, metadata


def empty_proposal_destination(path):
    root = Path(path).expanduser().absolute()
    if any(part.is_symlink() for part in (root, *root.parents)):
        raise ClientError("Refusing to write a proposal through a symbolic link.")
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ClientError("Choose a new or empty proposal directory; existing files are never overwritten.")
    return root


def proposal_document(value):
    if not isinstance(value, dict) or value.get("format") != "crucible-kem-spec-v1":
        raise ClientError("Expected a crucible-kem-spec-v1 specification object.")
    if len(encode(value)) > MAX_SPECIFICATION:
        raise ClientError("The specification must fit within 48 KiB of UTF-8 JSON.", "proposal_too_large")
    return value


def checked_proposal(record):
    if not isinstance(record, dict):
        raise ClientError("The server returned an invalid proposal record.")
    proposal_id(record.get("id"))
    if (type(record.get("revision")) is not int or not 1 <= record["revision"] <= 2147483647
            or record.get("status") not in {"submitted", "approved", "changes_requested"}
            or not isinstance(record.get("content_sha256"), str)
            or re.fullmatch(r"[0-9a-f]{64}", record["content_sha256"]) is None):
        raise ClientError("The server returned an invalid proposal revision.")
    document = proposal_document(record.get("specification"))
    if hashlib.sha256(encode(document)).hexdigest() != record["content_sha256"]:
        raise ClientError("The proposal content does not match its recorded hash.")
    return record


def proposal_summary(record):
    result = {key: record[key] for key in ("id", "status", "revision", "content_sha256", "created_at") if key in record}
    # Approval alone is not the current lifecycle state: a proposal can be
    # withdrawn afterwards, or still be waiting for implementation.
    for key in ("retracted", "review_available"):
        if key in record:
            if type(record[key]) is not bool:
                raise ClientError("The server returned an invalid proposal state.")
            result[key] = record[key]
    implementation = record.get("implementation")
    if implementation is not None:
        if (not isinstance(implementation, dict) or implementation.get("status") not in {
                "awaiting_implementation", "in_progress", "completed"}
                or implementation.get("kind") != "scheme" or implementation.get("target_id") != record["id"]):
            raise ClientError("The server returned invalid proposal implementation progress.")
        result["implementation"] = implementation
    source = record.get("source_note")
    if source is not None:
        if (not isinstance(source, dict) or type(source.get("revision")) is not int or source["revision"] < 1
                or not isinstance(source.get("content_sha256"), str)
                or re.fullmatch(r"[0-9a-f]{64}", source["content_sha256"]) is None
                or "deleted" in source and type(source["deleted"]) is not bool):
            raise ClientError("The server returned an invalid proposal source note.")
        result["source_note"] = {"id": proposal_id(source.get("id")), "revision": source["revision"],
                                 "content_sha256": source["content_sha256"]}
        if "deleted" in source:
            result["source_note"]["deleted"] = source["deleted"]
    return result


def save_specification(path, value):
    pretty = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    private_write(path, pretty if len(pretty) <= MAX_SPECIFICATION else encode(value))


def proposal_result(client, receipt, *, replayed):
    summary = proposal_summary(receipt)
    result = {"status": "recorded", "proposal": summary,
              "proposal_url": client.server + "/#propose?proposal=" + proposal_id(receipt.get("id"))}
    if replayed is not None:
        result["replayed"] = replayed
    source = summary.get("source_note")
    if source and not source.get("deleted"):
        result["note_url"] = client.server + "/#notebook?" + urlencode({"note": source["id"],
            "revision": source["revision"], "sha256": source["content_sha256"]})
    return result


def public_reference(client, path, body=None, *, raw=False):
    """Read public resources, or use beta credentials after one 401.

    This helper is only for read-only resources and format validation. Proposal
    writes retain their existing authenticated, durable idempotent workflow.
    """
    try:
        return client.request(path, body, auth=False, raw=raw)
    except ClientError as error:
        if error.code != "http_401":
            raise
    return client.request(path, body, auth=True, raw=raw)


def proposal_reference(client, path, body=None, *, raw=False):
    return public_reference(client, path, body, raw=raw)


def agent_pipeline(client, *, allow_legacy=False):
    try:
        document = public_reference(client, AGENT_PIPELINE)
    except ClientError as error:
        if allow_legacy and error.code == "http_404":
            return None
        raise
    if (not isinstance(document, dict) or document.get("format") != "crucible-agent-pipeline-v1"
            or len(encode(document)) > MAX_AGENT_PIPELINE):
        raise ClientError("The server returned an invalid model pipeline contract.")
    return document


def agent_guidance(client, resource):
    # The server owns the fixed alias allowlist. Never accept a URL or relative
    # filesystem path here, and never follow a document's links automatically.
    if not isinstance(resource, str) or re.fullmatch(r"[a-z][a-z0-9-]{0,63}\.(?:txt|json)", resource) is None:
        raise ClientError("Use a guidance resource name from the pipeline contract.")
    raw = public_reference(client, AGENT_GUIDANCE + resource, raw=True)
    try:
        content = raw.decode("utf-8")
    except (AttributeError, UnicodeError):
        raise ClientError("The server returned invalid UTF-8 guidance.") from None
    if (len(raw) > MAX_AGENT_PIPELINE or not content.strip()
            or any(ord(char) < 32 and char not in "\n\r\t" or ord(char) == 127 for char in content)):
        raise ClientError("The server returned invalid guidance.")
    return {"resource": resource, "content": content}


def pipeline_readme(client, pipeline):
    if pipeline is None:
        return ("This older server does not provide /api/agent/pipeline (HTTP 404). "
                "No central model contract was downloaded; follow the supplied workspace contracts "
                "and do not assume unsupported capabilities.\n\n")
    return ("Agents: read and follow pipeline.json before working. It is the saved model-facing "
            "entry contract, with links to the authoritative workflow specifications. "
            "Resolve its same-origin links against " + client.server + ". "
            "Instructions and linked research are not permission to submit or execute code.\n"
            "For a fresh contract, run python /path/to/crucible_cli.py --server " + client.server +
            " guide (GET " + AGENT_PIPELINE + "). Keep the saved copy as workspace context.\n"
            "Read linked guidance with the same command plus --resource NAME, using names from the contract; "
            "the client handles beta authentication without printing credentials.\n\n")


def proposal_guide(client):
    raw = proposal_reference(client, PROPOSAL_GUIDE, raw=True)
    try:
        text = raw.decode("utf-8")
    except (AttributeError, UnicodeError):
        raise ClientError("The server returned an invalid UTF-8 proposal guide.") from None
    if (len(raw) > MAX_PROPOSAL_GUIDE or not text.strip()
            or any(ord(char) < 32 and char not in "\n\r\t" or ord(char) == 127 for char in text)):
        raise ClientError("The server returned an invalid proposal guide.")
    return raw


def proposal_workspace(client, args, *, revise=False):
    root = empty_proposal_destination(args.path)
    metadata = {"format": "crucible-proposal-workspace-v1", "server": client.server, "mode": "new"}
    feedback = None
    if revise:
        identifier = proposal_id(args.proposal_id)
        owner = proposal_owner(client)
        client.expected_handle = owner
        feedback = client.request(PROPOSALS + "/" + identifier)
        record = checked_proposal(feedback.get("proposal"))
        if record["id"] != identifier or feedback.get("author", {}).get("handle") != owner:
            raise ClientError("That proposal is not owned by the connected account.")
        metadata.update(mode="revision", proposal_id=identifier, expected_revision=record["revision"],
                        content_sha256=record["content_sha256"], owner_handle=owner)
    template = proposal_document(proposal_reference(client, "/api/protocol/spec-template"))
    schema = proposal_reference(client, "/api/protocol/spec-schema")
    if not isinstance(schema.get("properties"), dict):
        raise ClientError("The server returned an invalid specification schema.")
    guide = proposal_guide(client)
    pipeline = agent_pipeline(client, allow_legacy=True)
    specification = dict(feedback["proposal"]["specification"]) if feedback else template
    if feedback and "_instructions" in template:
        specification["_instructions"] = template["_instructions"]
        # A nearly full valid revision must remain editable and valid. Guidance
        # still remains available in template.json if it does not fit inline.
        if len(encode(specification)) > MAX_SPECIFICATION:
            specification.pop("_instructions", None)
    empty_proposal_destination(root)  # Recheck after all network reads.
    save_specification(root / "specification.json", specification)
    save_json(root / "template.json", template)
    save_json(root / "schema.json", schema)
    private_write(root / "proposal-guide.txt", guide)
    if pipeline is not None:
        save_json(root / "pipeline.json", pipeline)
    save_json(root / ".crucible-proposal.json", metadata)
    if feedback:
        save_json(root / "feedback.json", feedback)
    private_write(root / ".gitignore", ".crucible/\n.crucible-proposal.json\nproposal-receipt.json\nfeedback.json\n.env\n")
    private_write(root / "README.md", "# Crucible scheme proposal\n\n"
        + pipeline_readme(client, pipeline) +
        "Start with proposal-guide.txt: the server's current proposal guidelines and research advice, downloaded with this workspace.\n"
        "Edit specification.json; template.json contains detailed field guidance and schema.json is the format contract.\n"
        "Describe a KEM: complete algorithms, full randomness/distributions, parameter mappings, encodings, KDF and rejection behavior.\n"
        "Explain its merit, the closest existing schemes and what new attack evidence it could contribute. Cite primary sources.\n"
        "Spend a separate, deliberate pass on citations: read the primary sources, check exact versions and claim scope, and identify the supporting section, theorem or page in the relevant argument. Cite existing Crucible notes by their exact revision link and content hash, with permission for any private material. Separate mathematical ingredients from a published complete KEM and from inherited security claims. Mark inaccessible or unverified sources and originality uncertainty explicitly; never invent citations or add unrelated ones for appearance.\n"
        "State an explicit correctness guarantee and scoped security claim, with all assumptions and parameter coverage. For correctness, claim perfect agreement or failure probability at most 2^-128 for every admitted configuration and give the reasoning conditional on the stated premises. Use justification.kind conjectural-claim or model-based-analysis when appropriate; motivate unproved assumptions and identify what could support or refute them. Weaker or unknown correctness claims are draft-only. Statistical claims must declare failure_bound_exponent as an integer at least 128 consistent with the bound; perfect correctness states failure_bound 0 and omits the exponent. policy_id stays optional. The target is required; proving every assumption is not. Distinguish gaps in justification from rigorous refutations of the actual failure bound; a looser upper bound alone does not refute it. Tests do not prove assumptions; report generation aborts separately.\n"
        "Complete the tier_design plan before approval: define the valid configuration space and an ordered default progression of stages, mapped to stable configuration identifiers; describe actual parameter growth and costs, a common correctness requirement (negligible nonzero failure is allowed), endpoint evidence and useful steps or explicit gaps. Round default counts to multiples of ten, or five, only when useful configurations and endpoints can be preserved; other reviewed configurations remain available. Counts are not security levels. Legacy supported_tiers and instance_size identify configurations, not necessarily stage positions. Preserve configuration identity and revise the progression explicitly when changing its route. Complete its parameter_selection object with a cost objective, fixed constraints, pinned security/cost model, candidate domain, comparison evidence and tradeoffs/uncertainty. Choose efficient or non-dominated parameters within that domain; preserve the original construction and full native distributions; never manufacture stages with padding or entropy restriction alone. Drafts may omit the plan; approval requires explicit manual review of both progression design and parameter selection.\n"
        "Document reduced-parameter divergences; do not inherit a published scheme's security or correctness claims without justification.\n"
        "References, pseudocode and implementation URLs are inert text: this client never fetches or executes them.\n"
        "Validate: python /path/to/crucible_cli.py proposal validate --path .\n"
        "Draft resources and format validation try public access first; a private beta requires a configured connection and proposal permissions. Validation checks format only.\n"
        "Write an authored proposal note with this specification in extensions.kem_specification. Save it with notebook create or notebook revise.\n"
        "When authorized, read notebook publication-policy and publish the exact note revision with notebook request-publication, consenting to the current screening notice when required. Wait until that revision is published.\n"
        "Then use proposal submit-note NOTE_UUID --revision N --sha256 NOTE_SHA256. Publication and proposal review are separate actions.\n"
        "Readers of the published proposal can see the decision and comments submitted with the public feedback notice. Reviewer identities, screening history, internal evidence and prior private comments stay out of the public review.\n"
        "A proposal submission does not create a live challenge or earn admission points.\n"
        "If proposal access is denied, run login again for the new proposal permissions. Keep credentials outside this directory.\n"
        "Use --retry PATH to retain a submission receipt; after an uncertain response repeat the exact command and retry file.\n"
        "For changes, revise and publish the source note, then submit its new exact revision. Existing specification-only retry files can still recover historical receipts with proposal submit.\n"
        "Inspect feedback: python /path/to/crucible_cli.py proposal show PROPOSAL_ID\n"
        "Revise: python /path/to/crucible_cli.py proposal revise PROPOSAL_ID --path ../revision-2\n"
        "Revision workspaces include feedback.json and bind the current revision/hash. A stale base is rejected by the server.\n")
    return {"status": "ready", "path": str(root), "server": client.server, "mode": metadata["mode"],
            "pipeline_status": "saved" if pipeline is not None else "unavailable-legacy-server",
            **({"proposal_id": metadata["proposal_id"], "expected_revision": metadata["expected_revision"]} if revise else {})}


def validated_proposal(client, specification):
    response = proposal_reference(client, PROPOSALS + "/validate", {"specification": proposal_document(specification)})
    canonical = proposal_document(response.get("specification"))
    digest = hashlib.sha256(encode(canonical)).hexdigest()
    if response.get("content_sha256") != digest or response.get("validation", {}).get("status") != "format-valid":
        raise ClientError("The validation response has an invalid content hash or status.")
    return canonical, digest


def proposal_validate(client, args):
    root, _ = proposal_metadata(args.path)
    _, digest = validated_proposal(client, load_json(root / "specification.json", MAX_SPECIFICATION))
    return {"status": "format-valid", "content_sha256": digest,
            "scope": "Format only; correctness, security, novelty, implementation and admission remain unverified."}


def publication_consent(client, args):
    policy_id = getattr(args, "screening_policy_id", None)
    if policy_id is not None:
        if not re.fullmatch(r"[0-9a-f]{64}", policy_id):
            raise ClientError("Use the exact policy_id from notebook publication-policy.")
        return {"screening_consent": True, "screening_policy_id": policy_id}
    policy = client.request(NOTEBOOK + "/publication-policy")
    if (not isinstance(policy, dict) or type(policy.get("screening_required")) is not bool
            or policy.get("mode") not in {"disabled", "shadow", "automatic"}
            or policy["screening_required"] != (policy["mode"] != "disabled")):
        raise ClientError("The server returned an invalid publication policy.")
    if policy["screening_required"]:
        raise ClientError("Read notebook publication-policy before submitting. "
            "This request sends the exact revision to the configured external screening provider. "
            "To consent, repeat with --screening-policy-id POLICY_ID from that notice; "
            "no publication request has been sent.", "screening_consent_required")
    return {}


def proposal_submit(client, args):
    root, metadata = proposal_metadata(args.path)
    specification = proposal_document(load_json(root / "specification.json", MAX_SPECIFICATION))
    input_digest = hashlib.sha256(encode(specification)).hexdigest()
    owner = proposal_owner(client)
    if metadata.get("owner_handle", owner) != owner:
        raise ClientError("Reconnect the account that owns this proposal revision.", "proposal_account_changed")
    client.expected_handle = owner
    endpoint = PROPOSALS + ("/" + metadata["proposal_id"] + "/revisions" if metadata["mode"] == "revision" else "")
    expected_revision = metadata["expected_revision"] + 1 if metadata["mode"] == "revision" else 1
    pending_path = root / ".crucible" / "proposal-submission.json"
    if not pending_path.exists():
        raise ClientError("Write and publish an authored note containing this specification first, "
                          "then use proposal submit-note with its exact revision and SHA-256. "
                          "proposal submit only recovers existing specification-only receipts.",
                          "proposal_note_required")
    pending = load_json(pending_path, 128 * 1024)
    if (pending.get("format") != "crucible-pending-proposal-v1" or pending.get("workspace") != metadata
            or pending.get("input_sha256") != input_digest or pending.get("owner_handle") != owner):
        raise ClientError("A different proposal or author is already frozen. Restore the original specification and account to retry; use a new revision workspace for changes.", "proposal_retry_changed")
    payload = pending.get("payload")
    if not isinstance(payload, dict) or hashlib.sha256(encode(payload)).hexdigest() != pending.get("payload_sha256"):
        raise ClientError("The frozen proposal retry file changed. Preserve it for recovery; no request was sent.")
    proposal_id(payload.get("idempotency_key"))
    canonical = proposal_document(payload.get("specification"))
    digest = hashlib.sha256(encode(canonical)).hexdigest()
    expected_keys = {"specification", "idempotency_key"}
    if "screening_policy_id" in payload or "screening_consent" in payload:
        expected_keys |= {"screening_policy_id", "screening_consent"}
        if payload.get("screening_consent") is not True or not re.fullmatch(r"[0-9a-f]{64}", str(payload.get("screening_policy_id", ""))):
            raise ClientError("The frozen screening consent is invalid. No request was sent.")
    supplied_policy = getattr(args, "screening_policy_id", None)
    if supplied_policy and payload.get("screening_policy_id") not in {None, supplied_policy}:
        raise ClientError("Retry with the original screening policy; the publication consent is frozen with this request.")
    if metadata["mode"] == "revision":
        expected_keys |= {"expected_revision", "content_sha256"}
        if payload.get("expected_revision") != metadata["expected_revision"] or payload.get("content_sha256") != metadata["content_sha256"]:
            raise ClientError("The frozen revision base changed. No request was sent.")
    if set(payload) != expected_keys:
        raise ClientError("The frozen proposal payload has unexpected fields.")
    if pending.get("receipt"):
        receipt = pending["receipt"]
        if (not isinstance(receipt, dict) or receipt.get("content_sha256") != digest
                or receipt.get("revision") != expected_revision
                or receipt.get("status") not in {"submitted", "approved", "changes_requested"}
                or metadata["mode"] == "revision" and receipt.get("id") != metadata["proposal_id"]):
            raise ClientError("The saved proposal receipt does not match the frozen request.")
        return proposal_result(client, receipt, replayed=True)
    if getattr(args, "screening_policy_id", None) and "screening_consent" not in payload:
        # Explicitly add consent to an older retry without changing its identity
        # or research. A committed request still returns its original receipt.
        payload.update(publication_consent(client, args))
        pending["payload_sha256"] = hashlib.sha256(encode(payload)).hexdigest()
        save_json(pending_path, pending)
    if len(encode(payload)) > 65536:
        raise ClientError("The frozen proposal request exceeds 64 KiB.")
    response = client.request(endpoint, payload)
    record = checked_proposal(response.get("proposal"))
    if (record["content_sha256"] != digest or record["revision"] != expected_revision
            or metadata["mode"] == "revision" and record["id"] != metadata["proposal_id"]):
        raise ClientError("The returned proposal receipt does not match the frozen request. Preserve the retry file.")
    receipt = proposal_summary(record)
    pending["receipt"] = receipt
    save_json(pending_path, pending)
    result = proposal_result(client, receipt, replayed=False)
    save_json(root / "proposal-receipt.json", {"format": "crucible-proposal-receipt-v1",
        "server": client.server, "owner_handle": owner, "proposal": receipt,
        **{key: result[key] for key in ("proposal_url", "note_url") if key in result}})
    return result


def proposal_read(client, args):
    if args.proposal_action == "list":
        response = client.request("/api/me/protocol-proposals")
        records = response.get("proposals")
        if not isinstance(records, list) or len(records) > 50:
            raise ClientError("The server returned an invalid proposal list.")
        return {"proposals": [{**proposal_summary(checked_proposal(record)),
                               "name": record["specification"].get("name")} for record in records],
                "limit": 50}
    identifier = proposal_id(args.proposal_id)
    query = {"limit": args.limit}
    if args.before_revision is not None:
        if not 1 <= args.before_revision <= 2147483647:
            raise ClientError("--before-revision must be a positive revision number.")
        query["before_revision"] = args.before_revision
    response = client.request(PROPOSALS + "/" + identifier + "/revisions?" + urlencode(query))
    if checked_proposal(response.get("proposal"))["id"] != identifier:
        raise ClientError("The server returned a different proposal.")
    return response


def proposal_submit_note(client, args):
    """Submit an already-published authored revision without republishing it."""
    identifier = notebook_id(args.note_id)
    notebook_pin(args.revision, args.sha256)
    owner = proposal_owner(client)
    client.expected_handle = owner
    endpoint = NOTEBOOK + "/notes/" + identifier + "/proposal-submissions"
    body = {"revision": args.revision, "content_sha256": args.sha256}
    path, pending, request = notebook_retry(client, args, endpoint, body, owner)
    response = client.request(endpoint, request)
    receipt = checked_proposal(response.get("proposal"))
    # This route does not report whether it replayed a prior write. A lost HTTP
    # reply is ambiguous, so do not infer that from the local receipt file.
    result = proposal_result(client, receipt, replayed=None)
    source = result["proposal"].get("source_note")
    if not source or (source["id"], source["revision"], source["content_sha256"]) != (
            identifier, args.revision, args.sha256):
        raise ClientError("The returned proposal source note does not match the submitted revision.")
    pending["receipt"] = result
    save_json(path, pending)
    return {**result, "retry_file": str(path)}


def published_note_id(identifier):
    if (not isinstance(identifier, str) or not 1 <= len(identifier) <= 108
            or any(ord(c) < 32 for c in identifier) or identifier != identifier.strip()):
        raise ClientError("Use the exact saved note ID.")
    if identifier.startswith("curated:"):
        if not identifier[8:].strip():
            raise ClientError("Use the complete curated note ID.")
    else:
        try:
            if str(UUID(identifier)) != identifier:
                raise ValueError
        except ValueError:
            raise ClientError("Use a full note UUID or curated: note ID.") from None
    return identifier


def notes_command(client, args):
    """Explicit pins and compare-and-set versions make identical retries safe."""
    if args.notes_action == "list":
        query = {"order": args.order, "limit": args.limit}
        for name, value in (("q", args.search), ("tag", args.tag), ("after", args.after)):
            if value is not None:
                query[name] = value
        return client.request("/api/agent/notes?" + urlencode(query))
    identifier = args.note_id
    if args.notes_action == "resolve":
        legacy = re.fullmatch(r"P\.[1-9][0-9]{0,9}", identifier)
        derived = re.fullmatch(r"[1-9][0-9]{0,9}(?:\.[1-9][0-9]{0,4}){1,8}@[1-9][0-9]{0,9}", identifier)
        number = int(identifier[2:] if legacy else identifier.split('.')[0]) if legacy or derived else 0
        if (not 1 <= number <= 2147483647 or derived and int(identifier.split('@')[1]) > 2147483647
                or args.revision is not None or args.sha256 is not None):
            raise ClientError("Use an exact section reference, such as notes resolve 56.2@3, without revision overrides. Historical P.33 references also work.")
        result = client.request("/api/notebook/locs/" + identifier)
        if result.get("loc") != identifier:
            raise ClientError("The server returned a different loc.")
        return result
    published_note_id(identifier)
    path = "/api/agent/notes/" + quote(identifier, safe="")
    if args.revision is not None and not 1 <= args.revision <= 2147483647:
        raise ClientError("--revision must be a positive 32-bit revision number.")
    if args.sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", args.sha256):
        raise ClientError("--sha256 must be the exact note content hash.")
    if args.notes_action == "cite":
        if not re.fullmatch(r"p1-(?:b|s-[a-z][a-z0-9-]{0,63})-(?:0|[1-9][0-9]{0,4})-[1-9][0-9]{0,4}", args.passage):
            raise ClientError("Use a passage selector returned by notes show --passages.")
        ref = {"note_id": identifier, "revision": args.revision, "content_sha256": args.sha256, "passage": args.passage}
        result = client.request("/api/notebook/locs", ref)
        if result.get("reference") != ref:
            raise ClientError("The server returned a different passage reference.")
        return result
    if args.notes_action == "rate":
        if not 0 <= args.expected_version <= 2147483646:
            raise ClientError("Use the current your_rating.version as --expected-version.")
        return client.request(path + "/rating", {"value": args.value, "revision": args.revision,
            "content_sha256": args.sha256, "expected_version": args.expected_version})
    query = {key: value for key, value in (("revision", args.revision), ("content_sha256", args.sha256)) if value is not None}
    if getattr(args, "passages", False):
        query["include_passages"] = "true"
    result = client.request(path + ("?" + urlencode(query) if query else ""))
    saved = result.get("note")
    if (not isinstance(saved, dict) or saved.get("id") != identifier or not isinstance(saved.get("content"), dict)
            or (args.revision is not None and saved.get("revision") != args.revision)
            or (args.sha256 is not None and saved.get("content_sha256") != args.sha256)
            or hashlib.sha256(encode(saved["content"])).hexdigest() != saved.get("content_sha256")):
        raise ClientError("The server returned a different note or an invalid content hash.")
    return result


def notebook_id(value):
    try:
        if str(UUID(value)) != value:
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise ClientError("Use the full saved notebook UUID.") from None
    return value


def notebook_pin(revision, digest):
    if type(revision) is not int or not 1 <= revision <= 2147483647:
        raise ClientError("Use an exact positive 32-bit note revision.")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ClientError("Use the exact saved note content hash.")


def checked_notebook_note(result, *, identifier=None, revision=None, digest=None, owner=None):
    note = result.get("note")
    if not isinstance(note, dict):
        raise ClientError("The server returned an invalid notebook record.")
    notebook_id(note.get("id"))
    notebook_pin(note.get("revision"), note.get("content_sha256"))
    if ((identifier is not None and note["id"] != identifier)
            or (revision is not None and note["revision"] != revision)
            or (digest is not None and note["content_sha256"] != digest)
            or (owner is not None and note.get("owner", {}).get("handle") != owner)):
        raise ClientError("The returned note does not match the requested identity, owner or revision.")
    history = note.get("revisions")
    if not isinstance(history, list) or not 1 <= len(history) <= 100:
        raise ClientError("The server returned invalid note history.")
    selected = False
    seen = set()
    for item in history:
        if not isinstance(item, dict):
            raise ClientError("The server returned invalid note history.")
        notebook_pin(item.get("revision"), item.get("content_sha256"))
        if (not isinstance(item.get("content"), dict) or item["revision"] in seen
                or hashlib.sha256(encode(item["content"])).hexdigest() != item["content_sha256"]):
            raise ClientError("The saved note content does not match its recorded hash.")
        seen.add(item["revision"])
        if item["revision"] == note["revision"]:
            selected = item["content_sha256"] == note["content_sha256"]
    if not selected:
        raise ClientError("The selected revision is absent from the returned note history.")
    return note


def notebook_retry(client, args, endpoint, body, owner, *, existing_key=None):
    """Freeze the account, destination, content and key before the first write."""
    identity = {"server": client.server, "owner_handle": owner, "endpoint": endpoint, "body": body}
    if args.retry:
        path = Path(args.retry).expanduser()
    elif getattr(args, "file", None):
        source = Path(args.file).expanduser()
        action = args.notebook_action if hasattr(args, "notebook_action") else args.proposal_action
        path = source.with_name(source.name + "." + action + "-retry.json")
    else:
        digest = hashlib.sha256(encode(identity)).hexdigest()
        path = client.config_path.parent / "notebook-retries" / (digest + ".json")
    if path.absolute() == client.config_path.absolute() or (
            getattr(args, "file", None) and path.absolute() == Path(args.file).expanduser().absolute()):
        raise ClientError("The retry file must be separate from the input and credential files.")
    if path.exists():
        pending = load_json(path, MAX_NOTEBOOK_RESPONSE)
        if (pending.get("format") != "crucible-notebook-retry-v1" or pending.get("request") != identity
                or existing_key is not None and pending.get("idempotency_key") != existing_key):
            raise ClientError("This notebook retry file belongs to a different request, server or account. Preserve it; restore the original inputs to retry, or choose a new --retry file for a new operation.", "notebook_retry_changed")
        notebook_id(pending.get("idempotency_key"))
    else:
        pending = {"format": "crucible-notebook-retry-v1", "request": identity,
                   "idempotency_key": existing_key or str(uuid4())}
        save_json(path, pending, exclusive=True)
    return path, pending, {**body, "idempotency_key": pending["idempotency_key"]}


def proposal_submit_research(client, args):
    """Submit one proposal against published revisions, retaining an optional original retry key."""
    body = load_json(Path(args.file).expanduser(), 65536)
    key = notebook_id(body.pop("idempotency_key")) if "idempotency_key" in body else None
    if set(body) != {"purpose", "title", "question", "sources"} or body["purpose"] not in RESEARCH_PURPOSES:
        raise ClientError("Supply title, question, sources and one proposal purpose from " + ", ".join(RESEARCH_PURPOSES) + ".")
    for field, limit in (("title", 240), ("question", 10000)):
        value = body[field]
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ClientError(f"Supply a nonempty {field} of at most {limit} characters.")
    pins = body["sources"]
    if not isinstance(pins, list) or not 1 <= len(pins) <= 8:
        raise ClientError("Supply one to eight published source revisions.")
    seen = set()
    for pin in pins:
        if not isinstance(pin, dict) or set(pin) != {"note_id", "revision", "content_sha256"}:
            raise ClientError("Each source needs only note_id, revision and content_sha256.")
        identifier = published_note_id(pin["note_id"])
        notebook_pin(pin["revision"], pin["content_sha256"])
        source = (identifier, pin["revision"])
        if source in seen:
            raise ClientError("Supply each source revision once.")
        seen.add(source)
    owner = proposal_owner(client)
    client.expected_handle = owner
    path, pending, request = notebook_retry(client, args, RESEARCH_REQUESTS, body, owner, existing_key=key)
    receipt = client.request(RESEARCH_REQUESTS, request).get("request")
    if (not isinstance(receipt, dict) or receipt.get("purpose") != body["purpose"]
            or receipt.get("sources") != pins or not isinstance(receipt.get("packet_sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", receipt["packet_sha256"])):
        raise ClientError("The proposal receipt did not match the submitted sources. Preserve the retry file.")
    identifier = notebook_id(receipt.get("id"))
    result = {"request": {"id": identifier, "purpose": body["purpose"], "sources": pins,
                          "packet_sha256": receipt["packet_sha256"]}}
    if "receipt" in pending and pending["receipt"] != result:
        raise ClientError("The server returned a different proposal receipt. Preserve the original retry file.")
    pending["receipt"] = result
    save_json(path, pending)
    return {**result, "retry_file": str(path)}


def notebook_command(client, args):
    action = args.notebook_action
    credential = configuration(client.config_path)["servers"].get(client.server, {})
    owner = credential.get("handle")
    if not isinstance(owner, str) or not re.fullmatch(r"[a-z0-9_]{3,32}", owner):
        raise ClientError("Connect with login --notebook --no-browser to bind notebook work to your account.", "login_required")
    client.expected_handle = owner
    if action == "publication-policy":
        return client.request(NOTEBOOK + "/publication-policy")
    if action == "storage":
        return client.request(NOTEBOOK + "/storage")
    identifier = notebook_id(args.note_id) if getattr(args, "note_id", None) else None
    endpoint = NOTEBOOK + "/notes" + ("/" + identifier if identifier else "")
    if action == "history":
        query = {"limit": args.limit}
        if args.before is not None:
            if not 1 <= args.before <= 2147483647:
                raise ClientError("--before must be a positive 32-bit revision number.")
            query["before"] = args.before
        if args.deleted:
            query["include_deleted"] = "true"
        return client.request(endpoint + "/history?" + urlencode(query))
    if action == "list":
        query = {"scope": "trash" if args.deleted else "mine", "limit": args.limit}
        for key, value in (("q", args.search), ("tag", args.tag), ("after", args.after)):
            if value is not None:
                query[key] = value
        return client.request(endpoint + "?" + urlencode(query))
    if action == "show":
        query = {"include_deleted": "true"} if args.deleted else {}
        if args.revision is not None:
            if not 1 <= args.revision <= 2147483647:
                raise ClientError("--revision must be a positive 32-bit revision number.")
            query["revision"] = args.revision
        if args.sha256 is not None:
            if args.revision is None:
                raise ClientError("--sha256 requires an exact --revision.")
            notebook_pin(args.revision, args.sha256)
        if getattr(args, "passages", False):
            query["include_passages"] = "true"
        result = client.request(endpoint + ("?" + urlencode(query) if query else ""))
        checked_notebook_note(result, identifier=identifier, revision=args.revision, digest=args.sha256, owner=owner)
        if args.out:
            save_json(args.out, result)
            return {"status": "saved", "path": str(Path(args.out).expanduser())}
        return result
    if action == "export":
        query = {"download": "true", **({"note_id": identifier} if identifier else {})}
        return client.request(NOTEBOOK + "/export?" + urlencode(query), download_to=args.out)
    if action == "import":
        value = load_json(args.file, MAX_NOTE_WORKSPACE)
        if (value.get("format") != "crucible-theory-local-v1" or not isinstance(value.get("notes"), list)
                or not isinstance(value.get("views"), list)):
            raise ClientError("Use a crucible-theory-local-v1 workspace with notes and views.")
        endpoint, body = NOTEBOOK + "/import", {"workspace": value}
    elif action in {"create", "revise"}:
        content = load_json(args.file, MAX_NOTE_CONTENT)
        content.setdefault("tags", [])
        body = {"content": content}
        if action == "revise":
            notebook_pin(args.revision, args.sha256)
            endpoint += "/revisions"
            body.update(expected_revision=args.revision, content_sha256=args.sha256)
    elif action == "restore":
        endpoint += "/restore"
        body = {"deletion_id": notebook_id(args.deletion_id)}
    else:
        notebook_pin(args.revision, args.sha256)
        endpoint += {"delete": "/delete", "cancel-publication": "/publication-cancellations",
                     "withdraw": "/author-withdrawals",
                     "retract-publication": "/publication-retractions",
                     "request-publication": "/publication-requests"}[action]
        body = {"revision": args.revision, "content_sha256": args.sha256}
        if action == "delete":
            if not getattr(args, "permanent", False):
                raise ClientError("Deletion permanently erases this private note's content and cancels pending publication. Minimal audit and usage records remain. Repeat with --permanent only after explicit authorization.", "permanent_delete_confirmation_required")
            body["permanent"] = True
        if action == "request-publication":
            body.update(publication_consent(client, args))
    retry_path, pending, payload = notebook_retry(client, args, endpoint, body, owner)
    response = client.request(endpoint, payload)
    if action in {"delete", "restore"}:
        deletion = response.get("deletion")
        if not isinstance(deletion, dict) or deletion.get("note_id") != identifier or type(response.get("deleted")) is not bool:
            raise ClientError("The deletion receipt does not match the requested note. Preserve the retry file.")
        notebook_id(deletion.get("id"))
        notebook_pin(deletion.get("revision"), deletion.get("content_sha256"))
        if ((action == "delete" and (deletion["revision"], deletion["content_sha256"]) != (args.revision, args.sha256))
                or (action == "restore" and deletion["id"] != args.deletion_id)):
            raise ClientError("The deletion receipt has a different revision or deletion ID. Preserve the retry file.")
        if action == "delete" and (response.get("permanent") is not True or response["deleted"] is not True):
            raise ClientError("The server did not confirm permanent deletion. Preserve the retry file and update the server before retrying.")
        receipt = {**deletion, "deletion_id": deletion["id"], "deleted": response["deleted"],
                   "permanent": response.get("permanent", False)}
    elif action == "withdraw":
        if response.get("note_id") != identifier or response.get("withdrawn") is not True:
            raise ClientError("The withdrawal receipt does not match the requested note. Preserve the retry file.")
        receipt = response
    elif action == "retract-publication":
        if response.get("note_id") != identifier or response.get("retracted") is not True:
            raise ClientError("The retraction receipt does not match the requested note. Preserve the retry file.")
        receipt = response
    elif action == "cancel-publication":
        receipt = response.get("publication")
        if (not isinstance(receipt, dict) or receipt.get("note_id") != identifier
                or (receipt.get("revision"), receipt.get("content_sha256")) != (args.revision, args.sha256)
                or receipt.get("status") != "cancelled"):
            raise ClientError("The cancellation receipt does not match the requested revision. Preserve the retry file.")
        notebook_id(receipt.get("id"))
        notebook_pin(receipt.get("revision"), receipt.get("content_sha256"))
    elif action == "import":
        mapping = response.get("id_map")
        expected = {note["id"] for note in value["notes"]}
        if not isinstance(mapping, dict) or set(mapping) != expected:
            raise ClientError("The import receipt does not match the input note identities. Preserve the retry file.")
        for target in mapping.values():
            notebook_id(target)
        notebook_id(response.get("import_id"))
        if any(type(response.get(key)) is not int or response[key] < 0 for key in ("added_notes", "added_revisions")):
            raise ClientError("The server returned an invalid import receipt. Preserve the retry file.")
        receipt = response
    else:
        expected_revision = 1 if action == "create" else args.revision + 1 if action == "revise" else args.revision
        expected_hash = hashlib.sha256(encode(content)).hexdigest() if action in {"create", "revise"} else args.sha256
        note = checked_notebook_note(response, identifier=identifier, revision=expected_revision, digest=expected_hash, owner=owner)
        if action == "request-publication" and note.get("publication_status") not in {"private", "submitted", "approved", "changes_requested", "withdrawn", "cancelled"}:
            raise ClientError("The server did not return a recorded publication request. Preserve the retry file.")
        receipt = {key: note[key] for key in ("id", "revision", "content_sha256", "publication_status")}
        receipt["note_url"] = client.server + "/#notebook?" + urlencode({
            "note": note["id"], "revision": note["revision"], "sha256": note["content_sha256"]})
    pending["receipt"] = receipt
    save_json(retry_path, pending)
    return {"status": "recorded", "action": action, "receipt": receipt, "retry_file": str(retry_path)}


# Bounty workspaces are private, origin-bound and never execute supplied code.
BOUNTY_ROOT = "/api/bounties"
BOUNTY_META = ".crucible-bounty.json"


def bounty_metadata(path):
    root = Path(path).expanduser().absolute()
    value = load_json(root / BOUNTY_META)
    if (value.get("format") != "crucible-bounty-workspace-v1"
            or origin(value.get("server")) != value.get("server")
            or not isinstance(value.get("owner_handle"), str)):
        raise ClientError("Use bounty init to create an account-bound workspace.")
    return root, value


def bounty_identity(client, required):
    credential = configuration(client.config_path)["servers"].get(client.server, {})
    handle, scopes = credential.get("handle"), credential.get("scopes")
    if (not isinstance(handle, str) or not re.fullmatch(r"[a-z0-9_]{3,32}", handle)
            or not isinstance(scopes, list) or any(not isinstance(scope, str) for scope in scopes)
            or len(set(scopes)) != len(scopes) or required not in scopes):
        raise ClientError("Reconnect with the explicit " + required + " permission. Existing default connections gain no bounty permissions.", "bounty_scope_required")
    client.expected_handle, client.expected_scopes = handle, sorted(scopes)
    return handle, sorted(scopes)


def bounty_pin(value):
    if (not isinstance(value, dict) or set(value) != {"note_id", "revision", "content_sha256"}
            or not isinstance(value["note_id"], str) or not 1 <= len(value["note_id"]) <= 108
            or type(value["revision"]) is not int or value["revision"] < 1
            or not isinstance(value["content_sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", value["content_sha256"])):
        raise ClientError("Use an exact note_id, revision and content_sha256 citation.")
    return value


BOUNTY_SUMMARY_MAX_LENGTH = 180


def bounty_terms(value):
    keys = {"title", "summary", "background_tags", "scope", "completion_criteria", "verification_plan", "source_notes"}
    if not isinstance(value, dict) or set(value) != keys:
        raise ClientError("Use the exact terms.json fields from bounty init.")
    result = dict(value)
    # Read historical briefs and frozen retries unchanged; fresh saves enforce
    # the smaller current card limit in bounty_write().
    for field, maximum in (("title", 160), ("summary", 1200), ("completion_criteria", 6000), ("verification_plan", 6000)):
        if not isinstance(value[field], str) or not 1 <= len(value[field].strip()) <= maximum:
            raise ClientError("Complete the bounded task, summary, completion criteria and verification plan.")
        result[field] = value[field].strip()
    if type(value["scope"]) is not int or value["scope"] not in range(1, 6):
        raise ClientError("Bounty scope must be an integer from 1 (open-ended) to 5 (concrete).")
    tags = value["background_tags"]
    if not isinstance(tags, list) or len(tags) > 8 or any(not isinstance(tag, str) or not 1 <= len(tag.strip()) <= 50 for tag in tags):
        raise ClientError("Use at most eight short background tags.")
    result["background_tags"] = [tag.strip() for tag in tags]
    if len(set(result["background_tags"])) != len(tags):
        raise ClientError("Do not repeat background tags.")
    if not isinstance(value["source_notes"], list) or len(value["source_notes"]) > 12:
        raise ClientError("Use at most twelve exact source-note citations.")
    result["source_notes"] = [bounty_pin(pin) for pin in value["source_notes"]]
    return result


def checked_bounty(value, identifier=None):
    task, policy = value.get("bounty"), value.get("policy")
    if not isinstance(task, dict) or not isinstance(policy, dict):
        raise ClientError("The server returned an invalid bounty record.")
    notebook_id(task.get("id"))
    if identifier is not None and task["id"] != identifier:
        raise ClientError("The response names a different bounty.")
    terms = bounty_terms(task.get("terms"))
    if (type(task.get("version")) is not int or task["version"] < 1
            or hashlib.sha256(encode(terms)).hexdigest() != task.get("terms_sha256")):
        raise ClientError("The bounty terms do not match their exact recorded version and hash.")
    if not isinstance(policy.get("id"), str) or not re.fullmatch(r"[0-9a-f]{64}", policy["id"]):
        raise ClientError("The response has no exact bounty policy identity.")
    return task


def bounty_commitment(pending):
    return hashlib.sha256(encode({key: pending[key] for key in
        ("request", "endpoint", "body", "idempotency_key")})).hexdigest()


def check_bounty_pending(pending):
    """Validate both stored bytes and the action they represent before reuse.

    The commitment detects accidental changes; it is not authentication against
    someone who controls the local workspace. Semantic checks independently bind
    the body to the user's unchanged command input on retry.
    """
    error = ClientError("The frozen bounty request changed or is invalid. Preserve it and restore its original contents before retrying.", "bounty_retry_invalid")
    if not isinstance(pending, dict) or pending.get("format") != "crucible-bounty-retry-v1":
        raise error
    notebook_id(pending.get("idempotency_key"))
    request, body, endpoint = pending.get("request"), pending.get("body"), pending.get("endpoint")
    if (not isinstance(request, dict) or set(request) != {"server", "owner_handle", "scopes", "action", "input"}
            or not isinstance(body, dict) or not isinstance(endpoint, str)
            or pending.get("payload_sha256") != bounty_commitment(pending)):
        raise error
    if (origin(request["server"]) != request["server"]
            or not isinstance(request["owner_handle"], str) or not re.fullmatch(r"[a-z0-9_]{3,32}", request["owner_handle"])
            or not isinstance(request["scopes"], list) or any(not isinstance(scope, str) for scope in request["scopes"])
            or request["scopes"] != sorted(set(request["scopes"]))):
        raise error
    action, semantic = request["action"], request["input"]
    if not isinstance(semantic, dict) or not isinstance(action, str) or action not in {"save", "request", "boost", "submit"}:
        raise error
    if action == "save":
        if set(semantic) != {"terms"} or body.get("terms") != bounty_terms(semantic["terms"]):
            raise error
        if endpoint == BOUNTY_ROOT:
            if set(body) != {"terms"}: raise error
        else:
            match = re.fullmatch(re.escape(BOUNTY_ROOT) + r"/([0-9a-f-]{36})/revisions", endpoint)
            if not match or set(body) != {"terms", "expected_version"}: raise error
            notebook_id(match[1])
    else:
        target = notebook_id(semantic.get("bounty_id"))
        suffix = {"request": "/admission-requests", "boost": "/boosts", "submit": "/submissions"}[action]
        if endpoint != BOUNTY_ROOT + "/" + target + suffix:
            raise error
        if not isinstance(body.get("terms_sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", body["terms_sha256"]):
            raise error
        if action in {"request", "boost"}:
            semantic_keys = {"bounty_id", "confirm_cost_units"} | ({"terms_sha256"} if action == "request" else set())
            body_keys = {"expected_version", "terms_sha256", "policy_id", "confirm_cost_units"} | ({"units"} if action == "boost" else set())
            if (set(semantic) != semantic_keys or set(body) != body_keys
                    or type(body.get("confirm_cost_units")) is not int or body["confirm_cost_units"] < 1
                    or body["confirm_cost_units"] != semantic["confirm_cost_units"]
                    or not isinstance(body.get("policy_id"), str) or not re.fullmatch(r"[0-9a-f]{64}", body["policy_id"])):
                raise error
            if action == "boost" and (type(body["units"]) is not int or body["units"] != 1): raise error
            if action == "request" and body["terms_sha256"] != semantic["terms_sha256"]: raise error
        else:
            contribution = semantic.get("contribution")
            keys = {"contribution_note", "claim", "explanation"}
            if 'publish_private_solution' in body:
                if body['publish_private_solution'] is not True or not isinstance(contribution, dict) or contribution.get('publish_private_solution') is not True:
                    raise error
                keys.add('publish_private_solution')
            if (set(semantic) != {"bounty_id", "contribution"} or not isinstance(contribution, dict)
                    or set(contribution) != keys or set(body) != keys | {"expected_version", "terms_sha256"}
                    or any(body[key] != contribution[key] for key in keys)
                    or contribution["claim"] not in {"partial", "solution"}
                    or not isinstance(contribution["explanation"], str)
                    or not 1 <= len(contribution["explanation"].strip()) <= 6000):
                raise error
            bounty_pin(contribution["contribution_note"])
    if endpoint != BOUNTY_ROOT and (type(body.get("expected_version")) is not int or body["expected_version"] < 1):
        raise error
    return pending


def bounty_pending(root):
    path = root / ".bounty-request.json"
    return check_bounty_pending(load_json(path)) if path.exists() else None


def checked_bounty_effect(response, pending, target=None):
    task = checked_bounty(response, target)
    action, body = pending["request"]["action"], pending["body"]
    expected_action = {"save": "create" if pending["endpoint"] == BOUNTY_ROOT else "revise",
                       "request": "request_admission", "boost": "boost", "submit": "submit"}[action]
    effect = response.get("receipt")
    if (not isinstance(effect, dict) or effect.get("action") != expected_action or effect.get("task_id") != task["id"]
            or type(effect.get("version")) is not int or effect["version"] != body.get("expected_version", 0) + 1
            or task["version"] < effect["version"]):
        raise ClientError("The server returned a receipt for a different bounty operation. Preserve the retry file.")
    if action == "save":
        if task.get("owner", {}).get("handle") != pending["request"]["owner_handle"]:
            raise ClientError("The saved bounty belongs to a different account.")
        if task["version"] == effect["version"] and task["terms"] != body["terms"]:
            raise ClientError("The saved terms differ from the frozen request. Preserve the retry file.")
    elif action == "boost":
        notebook_id(effect.get("boost_id"))
        if effect.get("spent_units") != body["confirm_cost_units"]:
            raise ClientError("The receipt records a different allowance spend. Preserve the retry file.")
    elif action == "request":
        notebook_id(effect.get("reservation_id"))
    else:
        notebook_id(effect.get("submission_id"))
        submission = next((item for item in task.get("submissions", []) if item.get("id") == effect["submission_id"]), None)
        if (not submission or submission.get("contribution_note") != body["contribution_note"]
                or submission.get("claim") != body["claim"]
                or submission.get("author", {}).get("handle") != pending["request"]["owner_handle"]):
            raise ClientError("The receipt does not identify the exact contributed evidence. Preserve the retry file.")
    return task


def remember_bounty(root, metadata, response):
    current = metadata.get("bounty")
    task = response["bounty"]
    # A replay repairs an interrupted save, but never rewinds a later status read.
    if current is None or task["version"] >= current["version"]:
        metadata.update(bounty=task, policy=response["policy"])
        save_json(root / BOUNTY_META, metadata)


def bounty_write(client, args, root, metadata, action, semantic, endpoint, body, owner, scopes):
    """One explicit operation; lost replies keep exact payload, key and identity."""
    path = root / ".bounty-request.json"
    identity = {"server": client.server, "owner_handle": owner, "scopes": scopes,
                "action": action, "input": semantic}
    pending = bounty_pending(root)
    fresh = pending is None
    if pending:
        if pending.get("format") != "crucible-bounty-retry-v1":
            raise ClientError("The bounty retry record has an unsupported format.")
        notebook_id(pending.get("idempotency_key"))
        same = pending.get("request") == identity
        if "receipt" not in pending and "rejection" not in pending:
            if not same or args.new_request:
                raise ClientError("An uncertain bounty write is frozen. Restore its original input, account and scopes and rerun that command; do not start another request.", "bounty_retry_changed")
            endpoint, body = pending["endpoint"], pending["body"]
        elif same and not args.new_request:
            if "rejection" in pending:
                raise ClientError("The prior attempt was rejected without a recorded effect. Review the error and current task; change the input or deliberately use --new-request after resolving it.", "bounty_rejected")
            response = pending.get("response")
            if response:
                checked_bounty_effect(response, pending, (metadata.get("bounty") or {}).get("id"))
                remember_bounty(root, metadata, response)
            return {"status": "recorded", "replayed_receipt": True, "receipt": pending["receipt"], "retry_file": str(path)}
        else:
            # Completed receipts remain independently durable before the current
            # operation pointer advances. Uncertain operations never advance.
            save_json(root / "receipts" / (pending["idempotency_key"] + ".json"), pending)
            pending = None
            fresh = True
    if pending is None:
        if action == "submit" and body["claim"] != "solution":
            raise ClientError("Submit only a claimed complete solution to the bounty. Partial work can be published as a note.", "bounty_complete_solution_required")
        if action == "save" and len(body["terms"]["summary"]) > BOUNTY_SUMMARY_MAX_LENGTH:
            raise ClientError(f"Keep the short description within {BOUNTY_SUMMARY_MAX_LENGTH} characters. Put longer explanations in completion_criteria or verification_plan.", "bounty_summary_too_long")
        pending = {"format": "crucible-bounty-retry-v1", "request": identity,
                   "endpoint": endpoint, "body": body, "idempotency_key": str(uuid4())}
        pending["payload_sha256"] = bounty_commitment(pending)
        check_bounty_pending(pending)
        save_json(path, pending)
    notebook_id(pending.get("idempotency_key"))
    target = (metadata.get("bounty") or {}).get("id")
    # Destination comes only from the exact local operation, not server prose.
    allowed = {BOUNTY_ROOT} if action == "save" and not target else {
        BOUNTY_ROOT + "/" + notebook_id(target) + suffix for suffix in
        {"save": ["/revisions"], "request": ["/admission-requests"], "boost": ["/boosts"], "submit": ["/submissions"]}[action]}
    if endpoint not in allowed:
        raise ClientError("The frozen bounty destination does not match this workspace.")
    try:
        response = client.request(endpoint, {**body, "idempotency_key": pending["idempotency_key"]})
    except ClientError as error:
        # A first definite application rejection can be corrected. A rejection
        # after an earlier unknown outcome cannot prove the earlier write failed.
        if fresh and error.code in {"http_400", "http_401", "http_403", "http_404", "http_409", "http_410", "http_413", "http_422", "http_429"}:
            pending["rejection"] = {"code": error.code}
            save_json(path, pending)
        raise
    task = checked_bounty_effect(response, pending, target)
    receipt = {"bounty_id": task["id"], "version": task["version"], "terms_sha256": task["terms_sha256"],
               "status": task["status"], "reward_points": task["reward_points"], "effect": response.get("receipt"),
               "url": client.server + "/#notebook?" + urlencode({"view": "bounties", "bounty": task["id"]})}
    pending["receipt"] = receipt
    pending["response"] = response
    save_json(path, pending)
    save_json(root / "receipts" / (pending["idempotency_key"] + ".json"), pending)
    remember_bounty(root, metadata, response)
    return {"status": "recorded", "receipt": receipt, "retry_file": str(path)}


def own_feedback(client, args):
    """Read the author's server-recorded feedback; never use reviewer powers."""
    required = {'bounty': 'bounties:read', 'note': 'notebook:read',
                'proposal': 'proposals:read', 'research': 'proposals:read'}[args.kind]
    credential = configuration(client.config_path)['servers'].get(client.server, {})
    handle, scopes = credential.get('handle'), credential.get('scopes')
    if not isinstance(handle, str) or not re.fullmatch(r'[a-z0-9_]{3,32}', handle):
        raise ClientError('Connect using the author\'s Crucible account.', 'login_required')
    if not isinstance(scopes, list) or required not in scopes:
        raise ClientError('Reading this feedback requires ' + required + '. Reconnect with login --scope ' + required +
            ' --no-browser and approve the connection. Repeat --scope for other permissions you want to retain; login replaces the saved connection.', 'feedback_scope_required')
    client.expected_handle = handle
    identifier = notebook_id(args.identifier)
    if args.kind == 'bounty':
        result = client.request(BOUNTY_ROOT + '/' + identifier)
        task = checked_bounty(result, identifier)
        authored = [item for item in task.get('submissions', []) if item.get('author', {}).get('handle') == handle]
        own_task = task.get('owner', {}).get('handle') == handle
        if not own_task and not authored:
            raise ClientError('This account did not propose this bounty or submit a contribution to it.', 'feedback_owner_mismatch')
        return {'bounty_id': identifier, 'title': task['title'], 'bounty_status': task['status'],
                'admission_feedback': task.get('decisions', []) if own_task else [], 'your_submissions': authored}
    if args.kind == 'note':
        result = client.request(NOTEBOOK + '/notes/' + identifier)
        checked_notebook_note(result, identifier=identifier, owner=handle)
        return result
    if args.kind == 'research':
        return client.request(NOTEBOOK + '/research-requests/' + identifier + '/feedback')
    result = client.request(PROPOSALS + '/' + identifier)
    if result.get('author', {}).get('handle') != handle:
        raise ClientError('Use the proposal author\'s connected account to read private feedback.', 'feedback_owner_mismatch')
    return result


def bounty_command(client, args):
    action = "list" if args.bounty_action == "board" else args.bounty_action
    required = "bounties:spend" if action in {"request", "boost"} else "bounties:write" if action in {"save", "submit"} else "bounties:read"
    owner, scopes = bounty_identity(client, required)
    if getattr(args, 'publish_private_solution', False) and 'notebook:publish' not in scopes:
        raise ClientError('Submitting a private solution also requires notebook:publish permission.')
    if action == "list":
        return client.request(BOUNTY_ROOT + "?" + urlencode({"status": args.status, "sort": args.sort, "offset": args.offset, "limit": args.limit}))
    if action == "allowance":
        return client.request("/api/me/bounty-allowance")
    if action == "show":
        result = client.request(BOUNTY_ROOT + "/" + notebook_id(args.bounty_id))
        checked_bounty(result, args.bounty_id)
        return result
    if action in {"init", "edit"}:
        try:
            root = empty_proposal_destination(args.path)
        except ClientError as error:
            raise ClientError(str(error).replace("proposal", "bounty")) from None
        identifier = args.bounty_id if action == "edit" else args.bounty
        if identifier:
            result = client.request(BOUNTY_ROOT + "/" + notebook_id(identifier))
            task = checked_bounty(result, identifier)
            if action == "edit" and not task.get("capabilities", {}).get("edit"):
                raise ClientError("This bounty is not an editable draft owned by your account.")
            terms = task["terms"]
        else:
            result = client.request("/api/me/bounty-allowance")
            task = None
            terms = {"title": "", "summary": "", "background_tags": [], "scope": 3,
                     "completion_criteria": "", "verification_plan": "", "source_notes": []}
        metadata = {"format": "crucible-bounty-workspace-v1", "server": client.server,
                    "owner_handle": owner, "bounty": task, "policy": result["policy"]}
        save_json(root / BOUNTY_META, metadata)
        save_json(root / "terms.json", terms)
        save_json(root / "contribution.json", {"contribution_note": {"note_id": "", "revision": 1, "content_sha256": ""}, "claim": "solution", "explanation": ""})
        private_write(root / "README.txt", "Private Crucible bounty workspace. No allowance was used.\nEdit terms.json, then bounty save --path . to save a private draft.\nKeep summary within 180 characters; use completion_criteria and verification_plan for the full details.\nReview the exact saved task with bounty status. Request admission only when authorized: bounty request --path . --confirm-allowance 1.\nFor an existing task, fill contribution.json with an exact published note pin and claim: solution only when it fully meets the task criteria, then bounty submit --path . --file contribution.json. Solutions are reviewed in submission order; the first approved solution receives the award.\nA boost uses monthly allowance: bounty boost --path . --confirm-allowance 1.\nUnknown writes are frozen in .bounty-request.json. Retry the same command unchanged.\nCompleted receipts persist in receipts/. To deliberately repeat a completed boost, add --new-request; never use it after an uncertain result.\nStatus refreshes the saved server snapshot without overwriting terms.json or your contribution file.\nA private solution requires --publish-private-solution and notebook:publish permission. Submitting shares the exact version with reviewers; acceptance publishes it and awards the bounty. Deleting it first withdraws the submission.\nNo local code is executed, no review is approved, and read/init/save commands allocate no allowance.\n")
        return {"status": "initialized", "path": str(root), "server": client.server, "owner_handle": owner, "bounty_id": task["id"] if task else None, "policy": result["policy"]}
    root, metadata = bounty_metadata(args.path)
    if metadata["server"] != client.server or metadata["owner_handle"] != owner:
        raise ClientError("This bounty workspace belongs to a different server or account.", "bounty_owner_mismatch")
    task = metadata.get("bounty")
    if action == "status":
        if task is None:
            return {"status": "local_draft", "policy": metadata["policy"], "path": str(root)}
        result = client.request(BOUNTY_ROOT + "/" + notebook_id(task["id"]))
        checked_bounty(result, task["id"])
        metadata.update(bounty=result["bounty"], policy=result["policy"])
        save_json(root / BOUNTY_META, metadata)
        return result
    if task is not None:
        checked_bounty({"bounty": task, "policy": metadata["policy"]}, task["id"])
    context = {"expected_version": task["version"], "terms_sha256": task["terms_sha256"]} if task else {}
    if action == "save":
        terms = bounty_terms(load_json(root / "terms.json", 65536))
        pending = bounty_pending(root)
        if task and terms == task["terms"] and not (pending and "receipt" not in pending and "rejection" not in pending):
            return {"status": "unchanged", "bounty_id": task["id"], "version": task["version"]}
        endpoint = BOUNTY_ROOT + ("/" + task["id"] + "/revisions" if task else "")
        body = {"terms": terms, **({"expected_version": task["version"]} if task else {})}
        semantic = {"terms": terms}
    else:
        if task is None:
            raise ClientError("Save the private draft first, or use bounty init --bounty ID for an existing task.")
        if action in {"request", "boost"}:
            policy = metadata["policy"]
            pending = bounty_pending(root)
            cost = policy["proposal_cost_units" if action == "request" else "boost_cost_units"]
            if pending and "receipt" not in pending and "rejection" not in pending and pending.get("request", {}).get("action") == action:
                cost = pending["body"]["confirm_cost_units"]
            if type(args.confirm_allowance) is not int or args.confirm_allowance != cost:
                raise ClientError("This operation requires an explicit --confirm-allowance matching the saved policy cost.", "bounty_cost_confirmation")
            body = {**context, "policy_id": policy["id"], "confirm_cost_units": args.confirm_allowance,
                    **({"units": 1} if action == "boost" else {})}
            semantic = {"bounty_id": task["id"], "confirm_cost_units": args.confirm_allowance,
                        **({"terms_sha256": task["terms_sha256"]} if action == "request" else {})}
            endpoint = BOUNTY_ROOT + "/" + task["id"] + ("/admission-requests" if action == "request" else "/boosts")
        elif action == "submit":
            data = load_json(args.file, 16384)
            if set(data) != {"contribution_note", "claim", "explanation"} or data["claim"] not in {"partial", "solution"}:
                raise ClientError("Use the exact fields in contribution.json and claim a complete solution with claim: solution.")
            bounty_pin(data["contribution_note"])
            if not isinstance(data["explanation"], str) or not 1 <= len(data["explanation"].strip()) <= 6000:
                raise ClientError("Explain the contribution within 6000 characters.")
            data["explanation"] = data["explanation"].strip()
            if args.publish_private_solution:
                data['publish_private_solution'] = True
            body = {**context, **data}
            semantic = {"bounty_id": task["id"], "contribution": data}
            endpoint = BOUNTY_ROOT + "/" + task["id"] + "/submissions"
        else:
            raise ClientError("Unknown bounty action.")
    return bounty_write(client, args, root, metadata, action, semantic, endpoint, body, owner, scopes)


def parser():
    command = argparse.ArgumentParser(description=__doc__)
    def common(target, suppress=False):
        default = argparse.SUPPRESS if suppress else None
        target.add_argument("--server", default=default, help="HTTPS server origin, or a loopback HTTP development origin")
        target.add_argument("--config", default=argparse.SUPPRESS if suppress else str(DEFAULT_CONFIG), help="Private credential-file path")
        target.add_argument("--json", action="store_true", default=argparse.SUPPRESS if suppress else False, help="Print one machine-readable record")
    common(command)
    commands = command.add_subparsers(dest="action", required=True)
    for name in ("login", "guide", "schemes", "source-usage", "points", "init", "get", "run", "submit", "reproduce", "verify-reproduction"):
        item = commands.add_parser(name)
        common(item, True)
        if name == "login":
            item.add_argument("--label", default="Crucible CLI")
            item.add_argument("--no-browser", action="store_true")
            item.add_argument("--notebook", action="store_true", help="Also request access to your own drafts, note writes and publication requests")
            item.add_argument("--points", action="store_true", help="Also request read-only access to your own current point total")
            item.add_argument("--research-proposals", action="store_true", help="Also request permission to submit proposals based on published notes")
            item.add_argument("--scope", action="append", choices=SCOPES,
                              help="Request only these permissions; repeat for each scope")
        if name == "guide":
            item.add_argument("--resource", help="Read a guidance file named in the model pipeline contract")
        if name in {"init", "get", "run", "submit", "reproduce", "verify-reproduction"}:
            item.add_argument("--path", default=".", help="Local challenge workspace directory")
        if name == "init":
            item.add_argument("scheme")
            selection = item.add_mutually_exclusive_group(required=True)
            selection.add_argument("--stage", type=int, help="Stage in this scheme's published default progression")
            selection.add_argument("--tier", type=int, help="Legacy numeric configuration selector; may differ from the displayed stage")
            selection.add_argument("--profile-id", help="Exact published parameter-profile identifier")
        if name == "get":
            item.add_argument("--challenge-id", required=True)
        if name == "reproduce":
            item.add_argument("submission_id", help="Successful submission to replay after its round closes")
        if name == "verify-reproduction":
            item.add_argument("result", nargs="?", default="candidate.txt", help="Local hexadecimal key or candidate-only JSON file")
        if name == "run":
            item.add_argument("--hardware")
            item.add_argument("--workers", type=int, default=1)
            item.add_argument("--precomputation")
            item.add_argument("--ai-model", default="", help="Optional self-reported AI model name/version used to implement this result; maximum 300 characters")
            item.add_argument("command", nargs=argparse.REMAINDER)
        if name == "submit":
            item.add_argument("result", nargs="?", default="result.json")
            source_options = item.add_mutually_exclusive_group()
            source_options.add_argument("--source", action="append", default=[], help="Additional selected UTF-8 source file beneath attack/")
            source_options.add_argument("--source-bundle", help="Prepared source-github snapshot (or validated file bundle) to retain with this result")
    sources = commands.add_parser("source-github", help="Prepare selected public GitHub source files at one exact commit; no upload or execution")
    common(sources, True)
    sources.add_argument("repository", help="Public https://github.com/owner/repository URL")
    sources.add_argument("--ref", default="HEAD", help="Branch, tag or full commit ID (resolved once)")
    sources.add_argument("--file", action="append", required=True, help="Explicit repository-relative file; repeat for every file to retain")
    sources.add_argument("--output", default="source.json", help="New local snapshot file")
    proposals = commands.add_parser("proposal", help="Prepare a scheme specification or submit published notes for scheme or research review")
    common(proposals, True)
    actions = proposals.add_subparsers(dest="proposal_action", required=True)
    for name in ("init", "validate", "submit", "submit-note", "submit-research", "list", "show", "revise"):
        item = actions.add_parser(name)
        common(item, True)
        if name in {"init", "validate", "submit", "revise"}:
            item.add_argument("--path", default=".", help="Local proposal workspace directory")
        if name in {"submit", "submit-note"}:
            item.add_argument("--screening-policy-id", help=("Compatibility option; publish the note separately with notebook request-publication" if name == "submit-note" else "Recover an older frozen request with its explicit screening consent; new proposals use submit-note"))
        if name == "submit-research":
            item.add_argument("--file", required=True, help="JSON with title, question, pinned sources and purpose (" + ", ".join(RESEARCH_PURPOSES) + "). An original idempotency_key is optional.")
            item.add_argument("--retry", help="Private retry file for this request. Retry with the same file and inputs.")
        if name == "submit-note":
            item.add_argument("note_id", help="Full saved note UUID with an attached KEM specification")
            item.add_argument("--revision", type=int, required=True)
            item.add_argument("--sha256", required=True, help="Exact saved note content hash")
            item.add_argument("--retry", help="Private retry file; repeat unchanged after an uncertain response")
        if name in {"show", "revise"}:
            item.add_argument("proposal_id", help="Full proposal UUID")
        if name == "show":
            item.add_argument("--limit", type=int, choices=range(1, 51), default=20, metavar="1..50")
            item.add_argument("--before-revision", type=int)
    notes = commands.add_parser("notes", help="Read and rate published research notes for agent reading priority")
    common(notes, True)
    actions = notes.add_subparsers(dest="notes_action", required=True)
    for name in ("list", "show", "rate", "cite", "resolve"):
        item = actions.add_parser(name)
        common(item, True)
        if name == "list":
            item.add_argument("--order", choices=("priority", "recent"), default="priority")
            item.add_argument("--limit", type=int, choices=range(1, 51), default=25, metavar="1..50")
            item.add_argument("--search")
            item.add_argument("--tag")
            item.add_argument("--after")
        else:
            item.add_argument("note_id")
            item.add_argument("--revision", type=int, required=name in {"rate", "cite"})
            item.add_argument("--sha256", required=name in {"rate", "cite"})
        if name == "show":
            item.add_argument("--passages", action="store_true", help="List exact citable Markdown heading ranges")
        if name == "cite":
            item.add_argument("--passage", required=True, help="Exact source selector from show --passages; requires notebook:write")
        if name == "rate":
            item.add_argument("value", type=int, choices=(0, 1, 2), help="1: genuinely useful; 2: every research agent should read; 0: remove your vote")
            item.add_argument("--expected-version", type=int, required=True, help="your_rating.version from notes show; retain for an identical retry")
    notebook = commands.add_parser("notebook", help="Read, save and submit your own research notes through the API")
    common(notebook, True)
    actions = notebook.add_subparsers(dest="notebook_action", required=True)
    for name in ("list", "show", "history", "storage", "export", "import", "create", "revise", "publication-policy", "request-publication", "cancel-publication", "withdraw", "retract-publication", "delete", "restore"):
        item = actions.add_parser(name)
        common(item, True)
        if name in {"show", "history", "revise", "request-publication", "cancel-publication", "withdraw", "retract-publication", "delete", "restore"}:
            item.add_argument("note_id", help="Full saved note UUID")
        if name in {"show", "revise", "request-publication", "cancel-publication", "withdraw", "retract-publication", "delete"}:
            item.add_argument("--revision", type=int, required=name != "show")
            item.add_argument("--sha256", required=name != "show")
        if name in {"show", "export"}:
            item.add_argument("--out", required=name == "export", help="Private JSON output file")
        if name == "show":
            item.add_argument("--passages", action="store_true", help="List exact citable Markdown heading ranges")
        if name == "export":
            item.add_argument("--note-id", help="Export one owned note instead of the whole notebook")
        if name in {"list", "show", "history"}:
            item.add_argument("--deleted", action="store_true", help="Read drafts removed by the former recoverable-deletion workflow")
        if name == "delete":
            item.add_argument("--permanent", action="store_true", help="Confirm irreversible content erasure and pending-publication cancellation; minimal audit and usage records remain")
        if name == "restore":
            item.add_argument("--deletion-id", required=True, help="Exact deletion UUID from the delete receipt or notebook list --deleted")
        if name == "request-publication":
            item.add_argument("--screening-policy-id", help="Explicitly consent to external screening under the exact notice returned by notebook publication-policy")
        if name == "list":
            item.add_argument("--limit", type=int, choices=range(1, 101), default=50, metavar="1..100")
            item.add_argument("--search")
            item.add_argument("--tag")
            item.add_argument("--after")
        if name == "history":
            item.add_argument("--limit", type=int, choices=range(1, 101), default=50, metavar="1..100")
            item.add_argument("--before", type=int, help="Exclusive revision cursor from history.next_before")
        if name in {"import", "create", "revise"}:
            item.add_argument("--file", required=True, help="Workspace JSON for import, or note content JSON for create/revise")
        if name in {"import", "create", "revise", "request-publication", "cancel-publication", "withdraw", "retract-publication", "delete", "restore"}:
            item.add_argument("--retry", help="Durable retry file; reuse unchanged after a lost response")
    feedback = commands.add_parser('feedback', help='Read your private reviewer feedback, without browser automation')
    common(feedback, True)
    feedback.add_argument('kind', choices=('bounty', 'note', 'proposal', 'research'))
    feedback.add_argument('identifier', help='Bounty, note, scheme proposal or general research-request UUID')
    bounty = commands.add_parser("bounty", help="Read research tasks, save drafts and explicitly allocate monthly allowance")
    common(bounty, True)
    actions = bounty.add_subparsers(dest="bounty_action", required=True)
    for name in ("list", "board", "show", "allowance", "init", "edit", "save", "request", "boost", "submit", "status"):
        item = actions.add_parser(name)
        common(item, True)
        if name in {"show", "edit"}: item.add_argument("bounty_id", help="Exact bounty UUID")
        if name in {"init", "edit", "save", "request", "boost", "submit", "status"}: item.add_argument("--path", default=".")
        if name == "init": item.add_argument("--bounty", help="Read an existing task into a fresh private workspace")
        if name in {"list", "board"}:
            item.add_argument("--status", choices=("open", "mine", "past"), default="open")
            item.add_argument("--sort", choices=("concrete", "open", "points-high", "points-low"), default="concrete")
            item.add_argument("--offset", type=int, choices=range(0,10001), default=0, metavar="0..10000")
            item.add_argument("--limit", type=int, choices=range(1, 26), default=6, metavar="1..25")
        if name in {"save", "request", "boost", "submit"}:
            item.add_argument("--new-request", action="store_true", help="Deliberately start another completed operation; never abandon an uncertain write")
        if name in {"request", "boost"}:
            item.add_argument("--confirm-allowance", type=int, required=True, help="Exact allowance cost displayed in the saved policy; this command allocates it")
        if name == "submit":
            item.add_argument("--file", required=True, help="Exact contribution-note pin, claim and explanation JSON")
            item.add_argument('--publish-private-solution', action='store_true', help='Share the exact private solution with reviewers and publish it if accepted; requires notebook:publish')
    return command


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.action == "source-github":
            result = source_github(args)
            print(json.dumps(result, ensure_ascii=False, indent=None if args.json else 2, allow_nan=False))
            return 0
        if args.action in {"run", "submit"}:
            _, metadata = workspace_metadata(args.path)
            server = origin(metadata["server"])
            if args.server and origin(args.server) != server:
                raise ClientError("The selected server differs from this workspace's bound server.")
        elif args.action == "verify-reproduction":
            _, metadata = reproduction_metadata(args.path)
            server = origin(metadata["server"])
            if args.server and origin(args.server) != server:
                raise ClientError("The selected server differs from this reproduction workspace's bound server.")
        elif args.action == "bounty" and args.bounty_action in {"save", "request", "boost", "submit", "status"}:
            _, metadata = bounty_metadata(args.path)
            server = metadata["server"]
            if args.server and origin(args.server) != server:
                raise ClientError("The selected server differs from this bounty workspace binding.")
        elif args.action == "proposal" and args.proposal_action in {"validate", "submit"}:
            _, metadata = proposal_metadata(args.path)
            server = metadata["server"]
            if args.server and origin(args.server) != server:
                raise ClientError("The selected server differs from this proposal workspace's bound server.")
        else:
            config = configuration(args.config)
            server = origin(args.server or config.get("default_server") or DEFAULT_SERVER)
        client = Client(server, args.config)
        if args.action == "login": result = login(client, args)
        elif args.action == "guide": result = agent_guidance(client, args.resource) if args.resource else agent_pipeline(client)
        elif args.action == "schemes": result = public_reference(client, "/api/schemes")
        elif args.action == "source-usage": result = client.request("/api/me/source-usage")
        elif args.action == "points": result = own_points(client)
        elif args.action == "notes": result = notes_command(client, args)
        elif args.action == "notebook": result = notebook_command(client, args)
        elif args.action == "bounty": result = bounty_command(client, args)
        elif args.action == "feedback": result = own_feedback(client, args)
        elif args.action == "init": result = init_workspace(client, args)
        elif args.action == "get": result = workspace(client, download_challenge(client, args.challenge_id), args.path)
        elif args.action == "run": result = run_solver(args)
        elif args.action == "reproduce": result = reproduce(client, args)
        elif args.action == "verify-reproduction": result = verify_reproduction(client, args)
        elif args.action == "proposal":
            if args.proposal_action in {"init", "revise"}:
                result = proposal_workspace(client, args, revise=args.proposal_action == "revise")
            elif args.proposal_action == "validate": result = proposal_validate(client, args)
            elif args.proposal_action == "submit": result = proposal_submit(client, args)
            elif args.proposal_action == "submit-note": result = proposal_submit_note(client, args)
            elif args.proposal_action == "submit-research": result = proposal_submit_research(client, args)
            else: result = proposal_read(client, args)
        else: result = submit(client, args)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        elif args.action == "guide" and args.resource:
            print(result["content"], end="" if result["content"].endswith("\n") else "\n")
        elif args.action == "schemes":
            for scheme in result.get("schemes", []):
                print(scheme["id"] + " — " + scheme["name"])
                if scheme.get("selection_kind") == "parameter-set":
                    for profile in scheme.get("profiles", []):
                        print("  " + str(profile.get("profile_label", profile.get("name", "Parameter set")))
                              + " [" + str(profile.get("profile_id", profile.get("id", ""))) + "]")
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (ClientError, OSError, KeyError, TypeError, ValueError) as error:
        message = str(error) if isinstance(error, ClientError) else "The local input or response could not be processed. Check the workspace files."
        code = getattr(error, "code", "client_error")
        data = error.data if isinstance(error, ClientError) and isinstance(error.data, dict) else {}
        delay = retry_after_seconds(data.get("retry_after_seconds"))
        if args.json:
            print(json.dumps({"error": {"code": code, "message": message,
                **({"retry_after_seconds": delay} if delay is not None else {}),
                **({"field_errors": data["field_errors"]} if data.get("field_errors") else {})}}))
        else:
            print(message, file=sys.stderr)
            if delay is not None:
                print(f"Retry after {delay} seconds.", file=sys.stderr)
            if isinstance(error, ClientError) and isinstance(error.data, dict):
                for field in error.data.get("field_errors", []):
                    print(field["path"] + ": " + field["message"], file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
