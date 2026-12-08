"""Explicit site admission boundary, separate from ownership and agent scopes.

Every registered route has a reviewed classification. Unknown paths are denied
in beta, including routes added after startup. Handlers still enforce resource
ownership, reviewer permissions, CSRF and authorization inside write transactions.
"""
from starlette.routing import Mount

PUBLIC = {
    ("GET", "/api/preview"),
    ("GET", "/api/preview/notes"), ("GET", "/api/preview/bounties"), ("GET", "/api/preview/people"),
    ("POST", "/api/auth/account/delete"),
    ("GET", "/preview"), ("GET", "/preview.js"), ("GET", "/preview.css"),
    ("GET", "/preview/notebook.css"), ("GET", "/preview/bounties.css"),
    ("GET", "/registration.js"),
    ("GET", "/orientation.js"),
    ("GET", "/proposal-implementation.js"),
    ("GET", "/assets/resi-logo.png"),
    ("GET", "/assets/crucible-icon-light.svg"), ("GET", "/assets/crucible-icon-dark.svg"),
    ("GET", "/assets/crucible-mark.svg"),
    ("GET", "/assets/people/andrew-huang.jpg"), ("GET", "/assets/people/christine-li.jpg"),
    ("GET", "/assets/people/jonathan-lu.jpg"), ("GET", "/assets/people/alex-poremba.jpg"),
    ("GET", "/assets/people/yihui-quek.jpg"), ("GET", "/assets/people/akshar-ramkumar.jpg"),
    ("GET", "/vendor/resi/cardo-normal-400-latin.woff2"),
    ("GET", "/vendor/resi/cardo-normal-700-latin.woff2"),
    ("GET", "/vendor/resi/plex-sans-normal-100-700-latin.woff2"),
    ("GET", "/"), ("GET", "/styles.css"), ("GET", "/app.js"), ("GET", "/bootstrap.js"),
    ("GET", "/math.js"), ("GET", "/assumptions.js"), ("GET", "/proposal-retractions.js"), ("GET", "/resource-metrics.js"), ("GET", "/graph-points.js"), ("GET", "/assets/crucible-logo.png"),
    ("GET", "/health"), ("GET", "/api/session"), ("GET", "/api/agent/client"),
    ("POST", "/api/auth/register"), ("POST", "/api/auth/login"),
    ("POST", "/api/auth/registration/start"), ("POST", "/api/auth/registration/status"),
    ("POST", "/api/auth/registration/email"),
    ("POST", "/api/auth/registration/change-email"),
    ("POST", "/api/auth/registration/verify"), ("POST", "/api/auth/registration/resend"),
    ("POST", "/api/auth/registration/complete"), ("POST", "/api/auth/registration/cancel"),
    ("POST", "/api/auth/logout"), ("POST", "/api/agent/connect/start"),
    ("POST", "/api/auth/github/start"), ("GET", "/api/auth/github/callback"),
    ("GET", "/api/auth/github/pending"), ("POST", "/api/auth/github/complete"),
    ("POST", "/api/auth/password/reset/start"), ("POST", "/api/auth/password/reset/complete"),
    ("POST", "/api/agent/connect/poll"),
    ("GET", "/api/access/status"),
    ("POST", "/api/access/invitations/inspect"),
    ("POST", "/api/access/invitations/verify/start"),
    ("POST", "/api/access/invitations/redeem"),
    ("POST", "/api/access/signup-links/inspect"),
    ("POST", "/api/access/signup-links/invitations"),
    ("POST", "/api/access/join-requests"),
    ("POST", "/api/access/join-requests/{request_id}/verify"),
    ("POST", "/api/access/join-requests/{request_id}/resend"),
}

# Explicit paths from the existing application. This is deliberately not a
# prefix exemption: adding a route requires choosing its audience here.
MEMBER_PATHS = {
    "/api/feedback",
    "/api/proposal-implementations", "/api/proposal-implementations/{kind}/{target_id}",
    "/api/proposal-implementations/{kind}/{target_id}/events",
    "/api/notebook/statement-workflow/context", "/api/notebook/statement-workflow/targets",
    "/api/notebook/statement-workflow/targets/{target_id}",
    "/api/notebook/statement-workflow/updates", "/api/notebook/statement-workflow/updates/{update_id}",
    "/api/notebook/statement-workflow/updates/{update_id}/review",
    "/api/protocol/note-justifications",
    "/api/bounties", "/api/bounties/review-queue", "/api/me/bounty-allowance",
    "/api/bounties/proposals", "/api/bounties/{task_id}/proposals",
    "/api/bounties/{task_id}", "/api/bounties/{task_id}/revisions",
    "/api/bounties/{task_id}/admission-requests", "/api/bounties/{task_id}/admission-decisions",
    "/api/bounties/{task_id}/withdrawals", "/api/bounties/{task_id}/cancellations",
    "/api/bounties/{task_id}/deletions", "/api/bounties/{task_id}/closures",
    "/api/bounties/{task_id}/boosts", "/api/bounties/{task_id}/submissions",
    "/api/bounties/{task_id}/submissions/{submission_id}/decisions",
    "/api/protocol/resources", "/api/resource-publications/{publication_id}/download",
    "/api/protocol/resource-methodology/evidence/{checksum}",
    "/api/agent/pipeline", "/api/agent/guidance/{resource_name}",
    "/api/agent/notes", "/api/agent/notes/{note_id}", "/api/agent/notes/{note_id}/rating",
    "/openapi.json", "/api/schemes", "/api/challenges",
    "/api/challenges/{challenge_id}/download", "/api/challenges/{challenge_id}/submit",
    "/api/methods", "/api/methods/{method_id}/source", "/api/methods/{method_id}/source/download", "/api/me/source-usage",
    "/api/leaderboard", "/api/submissions/{submission_id}", "/api/me/submissions", "/api/me/points",
    "/api/submissions/{submission_id}/reproduction", "/api/submissions/{submission_id}/reproduction/check",
    "/map/{asset_name}",
    "/notebook/{asset_name}", "/api/protocol/source", "/api/protocol/artifacts",
    "/api/notebook/research-requests", "/api/notebook/research-requests/{request_id}",
    "/api/notebook/research-requests/{request_id}/assessments",
    "/api/notebook/research-requests/{request_id}/feedback",
    "/api/notebook/research-requests/{request_id}/retraction",
    "/api/notebook/timeline", "/api/notebook/graph", "/api/notebook/notes", "/api/notebook/storage", "/api/notebook/notes/{note_id}/history", "/api/notebook/notes/{note_id}",
    "/api/notebook/notes/{note_id}/rating",
    "/api/notebook/curated-note-numbers", "/api/notebook/tags",
    "/api/notebook/locs", "/api/notebook/locs/{loc}",
    "/api/notebook/publication-policy", "/api/notebook/publication-status",
    "/api/notebook/notes/{note_id}/private-shares",
    "/api/notebook/private-shares", "/api/notebook/private-shares/{share_id}/response",
    "/api/notebook/notes/{note_id}/revisions", "/api/notebook/export",
    "/api/notebook/import", "/api/notebook/imports/{import_id}",
    "/api/notebook/notes/{note_id}/proposal-submissions",
    "/api/notebook/notes/{note_id}/publish-and-submit",
    "/api/notebook/notes/{note_id}/publication-requests",
    "/api/notebook/notes/{note_id}/publication-cancellations",
    "/api/notebook/notes/{note_id}/publication-retractions",
    "/api/notebook/notes/{note_id}/author-withdrawals",
    "/api/notebook/notes/{note_id}/delete", "/api/notebook/notes/{note_id}/restore",
    "/api/notebook/notes/{note_id}/publication-withdrawals",
    "/api/notebook/notes/{note_id}/publication-reviews",
    "/api/notebook/notes/{note_id}/publication-review-draft", "/api/notebook/review-queue",
    "/api/protocol/correctness", "/api/protocol/artifact-source", "/api/protocol/example",
    "/api/protocol/reference-method", "/api/protocol/benchmarks", "/api/protocol/assumptions", "/api/protocol/evidence-note",
    "/api/agent/connect/{code}", "/api/agent/connect/{code}/approve", "/api/agent/connect/{code}/deny",
    "/api/agent/tokens", "/api/agent/tokens/{token_id}/revoke",
    "/api/people", "/api/people/{handle}", "/api/people/{handle}/milestones", "/api/me/profile",
    "/api/targets", "/api/contributions", "/api/contributions/{contribution_id}",
    "/api/contributions/{contribution_id}/revisions", "/api/protocol/spec-schema",
    "/api/protocol/spec-template", "/api/protocol/proposal-guide", "/api/protocol/spec", "/api/protocol/proposals/validate",
    "/api/protocol/proposals", "/api/me/protocol-proposals", "/api/protocol/review-queue",
    "/api/protocol/proposals/{proposal_id}/revisions", "/api/protocol/proposals/{proposal_id}/reviews",
    "/api/protocol/proposals/{proposal_id}/retraction",
    "/api/protocol/proposals/{proposal_id}",
    "/api/access/invitations", "/api/access/invitations/{invitation_id}/revoke",
    "/api/access/invitations/send", "/api/access/invitations/{invitation_id}/resend",
    "/api/access/invitation-links", "/api/access/invitation-links/{link_id}/assign",
    "/api/access/invitations/{invitation_id}/renew",
    "/api/access/join-requests", "/api/access/join-requests/{request_id}/decision",
    "/api/access/join-requests/{request_id}/retry-notifications",
    "/api/access/accounts", "/api/access/accounts/{user_id}", "/api/access/accounts/{user_id}/moderation",
    "/api/access/accounts/{user_id}/discard-registration",
    "/api/access/accounts/{user_id}/delete",
    "/api/access/members", "/api/access/members/{user_id}/revoke",
    "/api/access/members/{user_id}/suspend",
    "/api/access/members/{user_id}/restore",
}


class AccessPolicy:
    def __init__(self):
        self.routes = ()

    def register(self, routes):
        classified = []
        for route in routes:
            if isinstance(route, Mount):
                if route.path != "/vendor/katex":
                    raise RuntimeError(f"Unclassified static mount: {route.path}")
                classified.append((route.path_regex, {"GET", "HEAD"}, "public", route.path))
                continue
            for method in route.methods or ():
                audience = "public" if (method, route.path) in PUBLIC else "member" if route.path in MEMBER_PATHS else None
                # FastAPI's OpenAPI route includes HEAD automatically.
                if method == "HEAD" and ("GET", route.path) in PUBLIC:
                    audience = "public"
                if audience is None:
                    raise RuntimeError(f"Unclassified route: {method} {route.path}")
                classified.append((route.path_regex, {method}, audience, route.path))
        self.routes = tuple(classified)

    def resolve(self, method, path):
        """Return the first classified route, in the application's route order."""
        for expression, methods, audience, template in self.routes:
            if expression.fullmatch(path) and method in methods:
                return audience, template
        return None

    def audience(self, method, path):
        route = self.resolve(method, path)
        if route is None and method == "HEAD":
            route = self.resolve("GET", path)
        return route[0] if route else None
