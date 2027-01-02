"""
SAATH — Hinglish Customer Support Agent Platform

Install:
    python -m pip install --upgrade streamlit requests

Run:
    python -m streamlit run app.py

Customer Help Centre:
    http://localhost:8501

Admin and Refund Approvals:
    http://localhost:8501/admin

Backend:
    http://127.0.0.1:8000

Single-file Streamlit frontend.
No hardcoded demo customers.
No new backend endpoints.

Note:
Guest sessions are not authenticated customer accounts.
The approval queue is browser-local because the existing
backend does not provide a global pending-refunds endpoint.
Decision history is retained in the current staff session.
"""

import copy
import html
import os
import re
import uuid
from urllib.parse import quote

import requests
import streamlit as st


# =========================================================
# PAGE CONFIGURATION
# =========================================================

st.set_page_config(
    page_title="Saath | Customer Care",
    page_icon="🛍️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

STORE_NAME = "Saath"

API_URL = os.environ.get(
    "SUPPORT_API_URL",
    "http://127.0.0.1:8000"
).rstrip("/")

MAX_CHARS = 4000

QUICK_LABELS = (
    "Track my order",
    "Returns policy",
    "Refund or damaged item",
    "Talk to support",
)

QUICK_PROMPTS = (
    "Mera order kahan hai?",
    "Return kitne din me kar sakte hain?",
    "Mera order damaged aaya hai, refund chahiye",
    "Mujhe insaan se baat karni hai",
)


# =========================================================
# BROWSER STORAGE AND GUEST IDENTITY
# =========================================================

def valid_guest(value):
    return (
        isinstance(value, str)
        and re.fullmatch(
            r"GUEST-[0-9a-f]{32}", value
        ) is not None
    )


BROWSER_JS = r"""
export default function(component) {

    const {
        data,
        parentElement,
        setStateValue
    } = component;

    const node = parentElement.querySelector(
        "#saath-storage-bridge"
    );

    const key = "saath-support:streamlit:v2";

    let available = true;

    function validGuest(value) {
        return typeof value === "string" &&
            /^GUEST-[0-9a-f]{32}$/.test(value);
    }

    function read() {

        const seed = data.guest_id;

        try {

            const saved = JSON.parse(
                window.localStorage.getItem(key) || "{}"
            );

            if (!validGuest(saved.guest_id)) {

                const initial = {
                    guest_id: seed,
                    threads: {},
                    pending: []
                };

                window.localStorage.setItem(
                    key,
                    JSON.stringify(initial)
                );

                return initial;
            }

            return {
                guest_id: saved.guest_id,

                threads:
                    saved.threads &&
                    typeof saved.threads === "object"
                    ? saved.threads
                    : {},

                pending:
                    Array.isArray(saved.pending)
                    ? saved.pending
                    : []
            };

        } catch (_) {

            available = false;

            return node._fallback || {
                guest_id: seed,
                threads: {},
                pending: []
            };
        }
    }

    function apply(state, cmd) {

        if (
            cmd.customer &&
            cmd.customer !== state.guest_id
        ) return;

        if (
            cmd.entry &&
            cmd.entry.customer_id !== state.guest_id
        ) return;

        if (cmd.op === "set_thread") {

            state.threads[cmd.customer] = cmd.thread;
        }

        if (
            cmd.op === "clear_thread" &&
            state.threads[cmd.customer] === cmd.thread
        ) {

            delete state.threads[cmd.customer];
        }

        if (cmd.op === "put_pending") {

            state.pending = state.pending.filter(
                p => p.thread_id !== cmd.entry.thread_id
            );

            state.pending.push(cmd.entry);
        }

        if (cmd.op === "remove_pending") {

            state.pending = state.pending.filter(
                p => !(
                    p.thread_id === cmd.thread &&
                    (
                        cmd.before == null ||
                        p.agent_count_before === cmd.before
                    )
                )
            );
        }

        if (cmd.op === "decision_sent") {

            state.pending = state.pending.map(
                p =>
                    p.thread_id === cmd.thread &&
                    p.agent_count_before === cmd.before
                    ? {...p, decision_sent: true}
                    : p
            );
        }
    }

    const commands = Array.isArray(data?.commands)
        ? data.commands
        : [];

    const state = read();

    node._fallback = state;

    const ack = [];

    if (!node._applied) {

        node._applied = new Set();
    }

    let changed = false;

    for (const cmd of commands) {

        if (!node._applied.has(cmd.id)) {

            apply(state, cmd);

            node._applied.add(cmd.id);

            changed = true;
        }

        ack.push(cmd.id);
    }

    if (changed) {

        node._fallback = state;

        try {

            window.localStorage.setItem(
                key,
                JSON.stringify(state)
            );

        } catch (_) {

            available = false;
        }
    }

    function send(snapshot) {

        const payload = {
            ...snapshot,
            ack,
            available
        };

        const fingerprint = JSON.stringify(payload);

        if (node._last !== fingerprint) {

            node._last = fingerprint;

            setStateValue("snapshot", payload);
        }
    }

    send(state);

    const listener = (event) => {

        if (event.key === key || event.key === null) {

            send(read());
        }
    };

    // Scroll automatically when a new message arrives.

    let scrollFrame = 0;

    function scrollLatest() {

        const chat = document.querySelector(
            ".st-key-chat_surface"
        );

        if (!chat) return;

        const messages = chat.querySelectorAll(
            ".message, .blocked"
        );

        const last = messages[messages.length - 1];

        const review = chat.querySelector(".review");

        const typing = chat.querySelector(".typing");

        if (!last && !review && !typing) {

            node._scrollSignature = "";

            return;
        }

        const signature = JSON.stringify([
            chat.querySelector(".chat-heading p")?.textContent,
            messages.length,
            last?.textContent,
            review?.textContent,
            Boolean(typing)
        ]);

        if (node._scrollSignature === signature) return;

        const target =
            chat.querySelector('[data-testid="stChatInput"]')
            || typing
            || review
            || last;

        if (target) {

            node._scrollSignature = signature;

            target.scrollIntoView({
                block: "nearest",
                behavior: "auto"
            });
        }
    }

    function requestScroll() {

        cancelAnimationFrame(scrollFrame);

        scrollFrame = requestAnimationFrame(scrollLatest);
    }

    const scrollObserver = new MutationObserver(
        requestScroll
    );

    scrollObserver.observe(document.body, {
        childList: true,
        subtree: true,
        characterData: true
    });

    requestScroll();

    window.addEventListener("storage", listener);

    return () => {

        window.removeEventListener("storage", listener);

        scrollObserver.disconnect();

        cancelAnimationFrame(scrollFrame);
    };
}
"""


if not hasattr(st.components, "v2"):

    st.error(
        "Please update Streamlit: "
        "python -m pip install --upgrade streamlit"
    )

    st.stop()


storage_component = st.components.v2.component(
    "saath_browser_store",
    html=(
        '<div id="saath-storage-bridge" '
        'style="height:0;width:0;overflow:hidden"></div>'
    ),
    js=BROWSER_JS,
)


# =========================================================
# SESSION MANAGEMENT
# =========================================================

def empty_store():

    return {
        "guest_id": None,
        "threads": {},
        "pending": [],
    }


def normalize_store(raw):

    result = empty_store()

    if not isinstance(raw, dict):
        return result

    guest_id = raw.get("guest_id")

    if not valid_guest(guest_id):
        return result

    result["guest_id"] = guest_id

    threads = raw.get("threads", {})

    if isinstance(threads, dict):

        result["threads"] = {
            customer: thread
            for customer, thread in threads.items()
            if customer == guest_id
            and isinstance(thread, str)
            and thread
        }

    if isinstance(raw.get("pending"), list):

        for rec in raw["pending"]:

            if (
                isinstance(rec, dict)
                and rec.get("customer_id") == guest_id
                and isinstance(rec.get("thread_id"), str)
                and rec["thread_id"]
                and type(rec.get("agent_count_before")) is int
                and rec["agent_count_before"] >= 0
                and isinstance(rec.get("review_reply"), str)
            ):

                result["pending"].append({
                    "customer_id": rec["customer_id"],
                    "thread_id": rec["thread_id"],
                    "agent_count_before": rec["agent_count_before"],
                    "review_reply": rec["review_reply"],
                    "decision_sent": rec.get("decision_sent") is True,
                })

    return result


def apply_command(store, command):

    op = command["op"]

    thread = command.get("thread")

    customer = command.get("customer")

    before = command.get("before")

    if op == "set_thread":

        store["threads"][customer] = thread

    elif (
        op == "clear_thread"
        and store["threads"].get(customer) == thread
    ):

        store["threads"].pop(customer, None)

    elif op == "put_pending":

        entry = command["entry"]

        store["pending"] = [
            p for p in store["pending"]
            if p["thread_id"] != entry["thread_id"]
        ] + [entry]

    elif op == "remove_pending":

        store["pending"] = [
            p for p in store["pending"]
            if not (
                p["thread_id"] == thread
                and (
                    before is None
                    or p["agent_count_before"] == before
                )
            )
        ]

    elif op == "decision_sent":

        for p in store["pending"]:

            if (
                p["thread_id"] == thread
                and p["agent_count_before"] == before
            ):

                p["decision_sent"] = True


def initialize():

    defaults = {
        "store": empty_store(),
        "storage_commands": [],
        "storage_ready": False,
        "storage_available": True,
        "chat_cache": {},
        "guest_seed": "GUEST-" + uuid.uuid4().hex,
        "queued_send": None,
        "chat_notices": {},
        "admin_results": {},
        "admin_confirm": {},
        "admin_errors": {},
    }

    for key, value in defaults.items():

        if key not in st.session_state:

            st.session_state[key] = copy.deepcopy(value)


def synchronize_browser():

    commands = st.session_state.storage_commands

    result = storage_component(
        data={
            "commands": commands,
            "guest_id": st.session_state.guest_seed,
        },
        default={"snapshot": None},
        key="saath_browser_storage",
        height=1,
        on_snapshot_change=lambda: None,
    )

    snapshot = result.snapshot

    if not isinstance(snapshot, dict):
        return

    acknowledged = set(snapshot.get("ack", []))

    remaining = [
        cmd for cmd in commands
        if cmd["id"] not in acknowledged
    ]

    fresh = normalize_store(snapshot)

    if not valid_guest(fresh["guest_id"]):
        return

    old_guest = st.session_state.store.get("guest_id")

    if old_guest and old_guest != fresh["guest_id"]:

        st.session_state.chat_cache.clear()
        st.session_state.chat_notices.clear()
        st.session_state.admin_results.clear()
        st.session_state.admin_confirm.clear()
        st.session_state.admin_errors.clear()

        st.session_state.queued_send = None

        remaining = []

    for command in remaining:

        apply_command(fresh, command)

    st.session_state.store = fresh

    st.session_state.storage_commands = remaining

    st.session_state.guest_seed = fresh["guest_id"]

    st.session_state.storage_ready = True

    st.session_state.storage_available = snapshot.get(
        "available",
        True,
    )


def enqueue(op, **kwargs):

    command = {
        "id": uuid.uuid4().hex,
        "op": op,
        **kwargs,
    }

    apply_command(
        st.session_state.store,
        command,
    )

    st.session_state.storage_commands = [
        *st.session_state.storage_commands,
        command,
    ]


def pending_for(customer, thread):

    return next(
        (
            p for p in st.session_state.store["pending"]
            if p["customer_id"] == customer
            and p["thread_id"] == thread
        ),
        None,
    )


def review_key(pending):

    return (
        f'{pending["thread_id"]}:'
        f'{pending["agent_count_before"]}'
    )


# =========================================================
# FASTAPI INTEGRATION
# =========================================================

class APIError(Exception):

    def __init__(self, status):

        super().__init__(f"HTTP {status}")

        self.status = status


def api(
    method,
    path,
    *,
    payload=None,
    params=None,
    headers=None,
    timeout=90,
):

    response = requests.request(
        method,
        API_URL + path,
        json=payload,
        params=params,
        headers=headers,
        timeout=(4, timeout),
    )

    if not response.ok:

        raise APIError(response.status_code)

    return response.json()


@st.cache_data(ttl=10, show_spinner=False)
def check_health():

    try:

        result = api(
            "GET",
            "/health",
            timeout=4,
        )

        status = result.get("status")

        return (
            isinstance(status, str)
            and status.strip().lower() not in (
                "",
                "offline",
                "unhealthy",
                "error",
                "failed",
                "down",
                "unavailable",
            )
        )

    except (
        requests.RequestException,
        APIError,
        ValueError,
        AttributeError,
    ):

        return False


def get_history(customer, thread):

    data = api(
        "GET",
        "/chat/" + quote(thread, safe="") + "/messages",
        params={"customer_id": customer},
        timeout=12,
    )

    if not isinstance(data, list) or any(
        not isinstance(m, dict)
        or m.get("role") not in ("customer", "agent")
        or not isinstance(m.get("text"), str)
        for m in data
    ):

        raise ValueError("Invalid history response")

    return data


def count_agents(messages):

    return sum(
        m["role"] == "agent"
        for m in messages
    )


def reconcile_pending(customer, thread, messages):

    pending = pending_for(
        customer,
        thread,
    )

    if (
        pending
        and count_agents(messages) > pending["agent_count_before"]
    ):

        enqueue(
            "remove_pending",
            thread=thread,
            before=pending["agent_count_before"],
        )

        st.session_state.chat_notices[customer] = (
            "Review complete. See the new reply below."
        )

        return True

    return False


def clear_missing(customer, thread):

    enqueue(
        "clear_thread",
        customer=customer,
        thread=thread,
    )

    enqueue(
        "remove_pending",
        thread=thread,
    )

    st.session_state.chat_cache[customer] = {
        "thread": None,
        "messages": [],
        "error": "",
        "ready": True,
    }

    st.session_state.chat_notices[customer] = (
        "Previous chat not found. Start a new conversation."
    )


def history_sync(customer, thread):

    cache = st.session_state.chat_cache.get(
        customer,
        {},
    )

    if not thread:

        st.session_state.chat_cache[customer] = {
            "thread": None,
            "messages": [],
            "error": "",
            "ready": True,
        }

        return

    try:

        messages = get_history(
            customer,
            thread,
        )

        st.session_state.chat_cache[customer] = {
            "thread": thread,
            "messages": messages,
            "error": "",
            "ready": True,
        }

        reconcile_pending(
            customer,
            thread,
            messages,
        )

    except APIError as error:

        if error.status == 404:

            clear_missing(customer, thread)

            return

        st.session_state.chat_cache[customer] = {
            "thread": thread,
            "messages": (
                cache.get("messages", [])
                if cache.get("thread") == thread
                else []
            ),
            "error": (
                f"Could not load conversation "
                f"(HTTP {error.status})."
            ),
            "ready": False,
        }

    except (requests.RequestException, ValueError):

        st.session_state.chat_cache[customer] = {
            "thread": thread,
            "messages": (
                cache.get("messages", [])
                if cache.get("thread") == thread
                else []
            ),
            "error": (
                "Could not load conversation. "
                "Check your connection."
            ),
            "ready": False,
        }


# =========================================================
# PREMIUM UI AND DESIGN SYSTEM
# =========================================================

CSS = """
<style>

/* ------------------- COLORS ------------------- */

:root {

    --ink: #252443;
    --indigo: #29234e;
    --paper: #fffdfa;
    --muted: #61596f;
    --line: #e8dfd9;

    --pink: #9a1b5c;
    --teal: #116274;
    --marigold: #d89621;
    --gold: #f3c974;
}


/* ------------------- APP ------------------- */

.stApp,
[data-testid="stAppViewContainer"] {

    background:
        radial-gradient(
            ellipse at 98% 3%,
            #fbe7c8 0%,
            transparent 44%
        ),
        radial-gradient(
            ellipse at 0% 92%,
            #eadff4 0%,
            transparent 43%
        ),
        #faf7f2 !important;

    color: var(--ink) !important;
}

.stApp,
.stApp button,
.stApp input,
.stApp textarea,
.stApp [data-testid="stMarkdownContainer"] {

    font-family:
        "Mukta",
        "Noto Sans Devanagari",
        "Nirmala UI",
        "Segoe UI",
        sans-serif !important;
}

.stApp h1,
.stApp h2,
.stApp h3,
.stApp p {

    color: var(--ink);
}

[data-testid="stMainBlockContainer"],
.block-container {

    max-width: 1340px !important;

    padding: 1.7rem 2.6rem 3rem !important;
}

[data-testid="stHeader"] {

    background: transparent !important;

    height: 0;
}

[data-testid="stToolbar"],
[data-testid="stDecoration"],
footer,
#MainMenu {

    display: none !important;
}

[data-testid="stVerticalBlock"] {

    gap: .85rem;
}

.st-key-saath_browser_storage {

    height: 0 !important;

    min-height: 0 !important;

    overflow: hidden;
}


/* ------------------- BRAND ------------------- */

.topbar {

    display: flex;

    align-items: center;

    justify-content: space-between;

    gap: 1.25rem;

    padding: .05rem 0 .95rem;

    border-bottom: 1px solid #d9d1c4;
}

.brand {

    display: flex;

    align-items: center;

    gap: 13px;
}

.brandmark {

    display: grid;

    place-items: center;

    width: 48px;

    height: 48px;

    border-radius: 15px;

    background:
        linear-gradient(
            145deg,
            #32275c,
            #6a3b72
        );

    color: #ffe5a9;

    font-family: Georgia, serif;

    font-weight: bold;

    font-size: 32px;

    box-shadow: 0 5px 15px #27243f22;
}

.brandname {

    font-size: 2rem;

    font-weight: 750;

    letter-spacing: -.07em;

    line-height: .94;
}

.brandname b {

    color: #ac7025;
}

.brandsub {

    color: var(--muted);

    font-size: .73rem;

    margin-top: 5px;
}

.connection {

    display: flex;

    align-items: center;

    gap: 8px;

    white-space: nowrap;

    color: #56485e;

    background: #fffbf4be;

    font-weight: 650;

    font-size: .79rem;

    padding: .48rem .8rem;

    border: 1px solid #dcd4c8;

    border-radius: 40px;
}

.dot {

    width: 8px;

    height: 8px;

    border-radius: 50%;

    background: #d69b32;

    box-shadow: 0 0 0 4px #f6e6c4;
}

.dot.offline {

    background: #726777;

    box-shadow: none;
}


/* ------------------- NAVIGATION ------------------- */

.st-key-nav_row {

    gap: .4rem !important;

    padding-bottom: .25rem;
}

[data-testid="stPageLink"] a {

    display: flex;

    align-items: center;

    gap: .42rem;

    padding: .52rem .85rem !important;

    border-radius: 9px !important;

    color: #655e70 !important;

    font-weight: 650 !important;

    background: transparent !important;
}

[data-testid="stPageLink"] a:hover {

    background: #e9e2d6 !important;

    color: var(--indigo) !important;
}

[data-testid="stPageLink"] a[aria-current="page"],
[data-testid="stPageLink"] a[data-active="true"],
[data-testid="stPageLink"] a[aria-current="true"],
[data-testid="stPageLink"] a[kind="pageLink-active"] {

    background: #e7e1eb !important;

    color: var(--indigo) !important;
}


/* ------------------- LEFT PANEL ------------------- */

.st-key-support_panel {

    position: relative;

    overflow: hidden;

    isolation: isolate;

    background:
        radial-gradient(
            ellipse at 100% 0%,
            #98547688 0%,
            transparent 62%
        ),
        linear-gradient(
            150deg,
            #393067,
            #27223e 82%
        ) !important;

    padding: 1.65rem !important;

    border: 1px solid #554269 !important;

    border-radius: 25px !important;

    box-shadow:
        0 20px 48px -28px #3c285b99 !important;
}

.st-key-support_panel::before {

    content: "";

    display: block;

    position: absolute;

    z-index: -1;

    width: 300px;

    height: 300px;

    border: 1px solid #e5b76d32;

    border-radius: 50%;

    right: -175px;

    top: -130px;

    box-shadow:
        0 0 0 24px #e5b76d0a,
        0 0 0 54px #e5b76d07;

    pointer-events: none;
}

.side-heading {

    padding: .4rem 0 .1rem;
}

.kicker {

    display: block;

    color: #efc07d;

    font-size: .71rem;

    font-weight: 700;

    letter-spacing: .11em;
}

.side-heading h1 {

    font-family: Georgia, serif !important;

    font-size: clamp(2.35rem, 3vw, 3.25rem);

    font-weight: normal;

    line-height: 1.08;

    letter-spacing: -.055em;

    margin: .85rem 0 1.1rem;

    color: #fff8ec !important;
}

.side-heading h1 span {

    color: #f3c974;

    font-style: italic;
}

.side-heading p {

    color: #d1c9dc !important;

    font-size: .91rem;

    line-height: 1.65;

    margin: 0;
}

.side-rule {

    height: 1px;

    background: #ffffff22;

    margin: .95rem 0 .25rem;
}


/* ------------------- SUPPORT TOPICS ------------------- */

.support-topics {

    background: #fffcf40a;

    border: 1px solid #ffffff24;

    border-radius: 19px;

    padding: 1.1rem;

    margin: .35rem 0 .25rem;

    box-shadow:
        inset 0 1px 0 #ffffff12;
}

.support-topics h2 {

    color: #fff9ee !important;

    font-size: 1.05rem;

    font-weight: 750;

    margin: 0 0 .75rem;

    padding: 0;

    letter-spacing: -.02em;
}

.support-topic {

    display: flex;

    align-items: flex-start;

    gap: .72rem;

    padding: .8rem 0;
}

.support-topic + .support-topic {

    border-top: 1px solid #ffffff18;
}

.support-topic strong {

    display: block;

    color: #fff9ee;

    font-size: .89rem;

    font-weight: 680;
}

.support-topic small {

    display: block;

    color: #e0d6e9;

    font-size: .78rem;

    line-height: 1.45;

    margin-top: 3px;
}

.topic-icon {

    display: grid;

    place-items: center;

    flex: 0 0 34px;

    width: 34px;

    height: 34px;

    border-radius: 10px;

    font-size: 1.25rem;

    font-weight: 700;

    color: #2b2244;
}

.topic-gold {

    background: #f5ce85;
}

.topic-pink {

    background: #f2b7d6;
}

.topic-teal {

    background: #a4e1dd;
}

.guide {

    display: block;

    padding: .8rem .05rem;

    border-top: 1px solid var(--line);

    color: var(--muted);

    font-size: .8rem;

    line-height: 1.45;
}

.guide strong {

    display: block;

    color: #4d435e;

    font-size: .86rem;

    font-weight: 680;

    margin-bottom: 3px;
}

.st-key-support_panel .guide {

    border-color: #ffffff22;

    color: #e4dbef;

    font-size: .84rem;
}

.st-key-support_panel .guide strong {

    color: #fff7e9;

    font-size: .9rem;
}

.language-guide {

    padding-top: 1rem;
}


/* ------------------- CHAT PANEL ------------------- */

.st-key-chat_surface,
.st-key-admin_access {

    background: #fffdfa !important;

    padding: 1.2rem 1.55rem !important;

    border: 1px solid #eadfd6 !important;

    border-radius: 25px !important;

    box-shadow:
        0 20px 60px -35px #583b6744 !important;

    min-width: 0;
}

.st-key-chat_bar {

    align-items: center !important;

    border-bottom: 1px solid #ede4df;

    padding-bottom: .85rem;
}

.chat-heading {

    display: flex;

    align-items: center;

    gap: 13px;

    min-width: 0;
}

.avatar {

    display: grid;

    place-items: center;

    background: #ece6f6;

    color: #4c3469;

    width: 49px;

    height: 49px;

    flex: 0 0 49px;

    border-radius: 15px;

    font-family: Georgia, serif;

    font-size: 26px;

    font-weight: bold;
}

.chat-heading h2 {

    font-size: 1.17rem;

    font-weight: 720;

    letter-spacing: -.025em;

    line-height: 1.16;

    margin: 0;
}

.chat-heading p {

    font-size: .79rem;

    color: var(--muted);

    margin: 4px 0 0;
}

[class*="st-key-new_chat_"] button {

    background: #fffaf1 !important;

    border-color: #dfc79d !important;

    color: #674819 !important;

    white-space: nowrap !important;

    min-height: 42px !important;
}


/* ------------------- HERO ------------------- */

.festive-welcome {

    text-align: center;

    padding: 2rem .15rem;

    margin: 1.25rem auto .75rem;

    max-width: 680px;
}

.festive-welcome .namaste {

    display: flex;

    align-items: center;

    justify-content: center;

    flex-wrap: wrap;

    gap: .35em;

    font-family: inherit !important;

    font-size: clamp(56px, 4.35vw, 64px);

    font-weight: 800 !important;

    letter-spacing: -.055em;

    line-height: 1.12;

    color: #512659 !important;

    margin: 0 0 .55rem;

    padding: 0;
}

.namaste-word {

    color: #512659;
}

@supports (background-clip: text)
or (-webkit-background-clip: text) {

    .namaste-word {

        background:
            linear-gradient(
                100deg,
                #35235a 0%,
                #81205f 58%,
                #a51d62 100%
            );

        background-clip: text;

        -webkit-background-clip: text;

        -webkit-text-fill-color: transparent;
    }
}

.namaste-emoji {

    font-size: .68em;

    letter-spacing: 0;

    -webkit-text-fill-color: initial;
}

.festive-welcome h2 {

    font-family: inherit;

    font-size: clamp(1.25rem, 2.1vw, 1.8rem);

    font-weight: 650;

    letter-spacing: -.025em;

    color: #322c4d !important;

    margin: .2rem 0 .7rem;
}

.festive-welcome p {

    color: #61596f !important;

    font-size: .92rem;

    line-height: 1.6;

    margin: 0 auto;

    max-width: 460px;
}


/* ------------------- QUICK ACTIONS ------------------- */

.quick-label {

    color: #4b435e;

    font-size: .85rem;

    font-weight: 700;

    margin: .35rem 0 0;
}

.st-key-topic_0 {

    --topic-bg: #f2edf9;
    --topic-border: #dfd1ef;
    --topic-ink: #50317d;
}

.st-key-topic_1 {

    --topic-bg: #fff1d6;
    --topic-border: #f0d5a0;
    --topic-ink: #785010;
}

.st-key-topic_2 {

    --topic-bg: #fce7f3;
    --topic-border: #efc6dd;
    --topic-ink: #8c1957;
}

.st-key-topic_3 {

    --topic-bg: #e5f3f6;
    --topic-border: #c4dfe6;
    --topic-ink: #125a70;
}

[class*="st-key-topic_"]
[data-testid="stButton"] button {

    min-height: 64px !important;

    padding: .85rem .9rem !important;

    border: 1px solid var(--topic-border) !important;

    border-left: 4px solid var(--topic-ink) !important;

    border-radius: 13px !important;

    color: var(--topic-ink) !important;

    background: var(--topic-bg) !important;

    box-shadow:
        0 6px 16px -12px #2b235b66;

    text-align: left !important;

    justify-content: flex-start !important;
}

[class*="st-key-topic_"] button p,
[class*="st-key-topic_"]
button [data-testid="stIconMaterial"] {

    color: var(--topic-ink) !important;

    font-weight: 650 !important;

    text-align: left !important;
}

[class*="st-key-topic_"]
button [data-testid="stIconMaterial"] {

    font-size: 1.15rem !important;
}

[class*="st-key-quick_"] button::after {

    content: "";

    flex: 0 0 7px;

    width: 7px;

    height: 7px;

    margin-left: auto;

    border-top:
        1.5px solid var(--topic-ink);

    border-right:
        1.5px solid var(--topic-ink);

    transform: rotate(45deg);
}

[class*="st-key-quick_"] button > div {

    flex: 1;

    text-align: left !important;
}

[class*="st-key-topic_"]
[data-testid="stButton"] button:hover:not(:disabled) {

    filter: brightness(.97);

    box-shadow:
        0 6px 18px -12px #33224a99;
}

[class*="st-key-topic_"] button:disabled {

    opacity: .75 !important;

    cursor: not-allowed;
}


/* ------------------- MESSAGES ------------------- */

.transcript {

    display: flex;

    flex-direction: column;

    gap: 1.1rem;

    padding: .4rem .1rem .65rem;
}

.message {

    display: flex;

    align-items: flex-end;

    gap: 9px;

    max-width: 100%;
}

.message.customer {

    justify-content: flex-end;
}

.message.agent {

    justify-content: flex-start;
}

.msg-avatar {

    display: grid;

    place-items: center;

    width: 32px;

    height: 32px;

    flex: 0 0 32px;

    background: #ede7f2;

    color: #4b3d5c;

    border-radius: 10px;

    font-size: 15px;

    font-family: Georgia, serif;
}

.bubble-wrap {

    max-width: min(86%, 680px);

    min-width: 0;
}

.msg-name {

    display: block;

    color: #756b80;

    font-size: .71rem;

    font-weight: 550;

    margin: 0 0 5px;
}

.customer .msg-name {

    text-align: right;
}

.bubble {

    white-space: pre-wrap;

    overflow-wrap: anywhere;

    background: #f5f0fa;

    color: #30283f;

    border: 1px solid #e6dcf1;

    border-radius:
        16px 16px 16px 5px;

    padding: .78rem 1rem;

    font-size: .94rem;

    line-height: 1.65;
}

.customer .bubble {

    background: var(--indigo);

    color: #fffdfa;

    border-color: var(--indigo);

    border-radius:
        16px 16px 5px 16px;
}

.blocked {

    font-size: .76rem;

    color: #7b7085;

    text-align: center;

    padding: .3rem;
}


/* ------------------- TYPING ------------------- */

.typing {

    display: flex;

    align-items: center;

    gap: 7px;

    background: #f2eaf7;

    color: #593e70;

    border: 1px solid #e7d8ef;

    border-radius: 12px;

    padding: .7rem .85rem;

    width: fit-content;

    font-size: .85rem;
}

.typing i {

    width: 6px;

    height: 6px;

    border-radius: 50%;

    background: #8865a0;

    animation: pulse 1.2s infinite;
}

.typing i:nth-child(2) {

    animation-delay: .18s;
}

.typing i:nth-child(3) {

    animation-delay: .36s;
}

@keyframes pulse {

    0%, 80%, 100% {

        opacity: .4;
    }

    40% {

        opacity: 1;
    }
}


/* ------------------- STATUS CARDS ------------------- */

.notice,
.review,
.decision {

    padding: .84rem 1rem;

    border-radius: 13px;

    border: 1px solid #ead8b5;

    background: #fcf1dc;

    color: #72521f;

    font-size: .88rem;

    line-height: 1.55;

    overflow-wrap: anywhere;
}

.notice strong,
.review strong,
.decision strong {

    display: block;

    margin-bottom: .18rem;
}

.review {

    background: #fff2d5;

    border: 1px solid #dfbf83;

    border-left: 5px solid #bd821d;

    color: #67450f;

    padding: 1rem 1.1rem;
}

.review strong {

    font-size: 1.04rem;

    color: #67450f;
}

.review small {

    display: block;

    margin-top: .45rem;

    font-size: .75rem;

    color: #765425;
}

.reply-text {

    white-space: pre-wrap;
}

.decision.approved {

    background: #e8f5eb;

    border-color: #9dcda9;

    color: #1f6237;
}

.decision.rejected {

    background: #fce9ea;

    border-color: #e9acb4;

    color: #922838;
}

.decision.neutral {

    background: #eee9f4;

    border-color: #d8cde5;

    color: #594675;
}

.chat-foot {

    color: #746c7d;

    font-size: .73rem;

    line-height: 1.5;
}

.composer-foot {

    text-align: center;

    margin-top: -.1rem;
}


/* ------------------- CONNECTION ------------------- */

.offline-inline {

    display: flex;

    align-items: center;

    gap: .7rem;

    color: #73644e;

    font-size: .81rem;

    line-height: 1.4;
}

.offline-inline strong {

    color: #72521f;
}

.st-key-connection_strip {

    background: #fff3d9 !important;

    border: 1px solid #e7ca91 !important;

    border-radius: 13px !important;

    padding: .45rem .75rem !important;

    align-items: center !important;
}

.st-key-connection_strip
[data-testid="stButton"] button {

    min-height: 34px !important;

    padding: .35rem .7rem !important;

    font-size: .78rem !important;

    background: #fffcf6 !important;

    border-color: #e3cda7 !important;
}


/* ------------------- STAFF DASHBOARD ------------------- */

.staff-banner {

    background:
        linear-gradient(
            120deg,
            #29234e,
            #53406d
        );

    color: #fffdfa;

    border-radius: 22px;

    padding: 1.45rem 1.7rem;

    box-shadow:
        0 14px 34px -24px #34234e88;
}

.staff-banner h1 {

    color: #fffdfa !important;

    font-size:
        clamp(1.8rem, 3vw, 2.65rem);

    font-weight: 780;

    letter-spacing: -.045em;

    margin: 0 0 .3rem;
}

.staff-banner p {

    color: #e9dff1 !important;

    margin: 0;
}

.staff-summary {

    padding: 1rem 1.2rem;

    border: 1px solid #eadfd6;

    background: #fffdfa;

    border-radius: 16px;

    min-width: 0;
}

.staff-summary strong {

    display: block;

    font-size: 1.7rem;

    color: #29234e;
}

.staff-summary span {

    font-size: .8rem;

    color: #61596f;

    font-weight: 650;
}

.staff-summary.pending {

    border-left: 4px solid #d89621;
}

.staff-summary.completed {

    border-left: 4px solid #116274;
}

.staff-latest {

    margin-bottom: .5rem;
}

.st-key-staff_workspace
[data-testid="stTabs"] [role="tab"] {

    font-weight: 650 !important;

    color: #29234e !important;

    white-space: normal !important;
}

.st-key-staff_workspace
[data-testid="stTabs"]
[role="tab"][aria-selected="true"] {

    color: #9a1b5c !important;
}

.st-key-staff_workspace
[data-baseweb="tab-highlight"] {

    background: #d89621 !important;
}

.access-title {

    font-size: .9rem;

    font-weight: 720;

    color: var(--ink);

    margin: 0;
}

.access-note {

    font-size: .78rem;

    color: var(--muted);

    line-height: 1.42;

    margin: .2rem 0 .3rem;
}

.admin-card h3 {

    font-size: 1.18rem;

    font-weight: 740;

    margin: 0;

    overflow-wrap: anywhere;
}

.admin-card p {

    font-size: .77rem;

    color: var(--muted);

    overflow-wrap: anywhere;

    margin: .25rem 0;
}

.queue-empty {

    display: grid;

    place-content: center;

    text-align: center;

    min-height: 250px;

    border: 1px dashed #d5cab8;

    border-radius: 21px;

    padding: 2rem;

    background: #fffdf9b8;
}

.queue-empty h3 {

    font-family: Georgia, serif;

    font-size: 1.7rem;

    font-weight: normal;

    letter-spacing: -.04em;

    margin: .35rem 0;
}

.queue-empty p {

    color: var(--muted);

    font-size: .9rem;
}

[class*="st-key-refund_card_"] {

    background: var(--paper) !important;

    border: 1px solid #e0d5e7 !important;

    border-radius: 20px !important;

    box-shadow:
        0 12px 28px -22px #53406766;
}

[class*="st-key-refund_card_"] .notice {

    border-left: 4px solid #b68327;
}


/* ------------------- NATIVE BUTTONS ------------------- */

.stButton > button,
.stFormSubmitButton > button {

    border-radius: 11px !important;

    border: 1px solid #e0d8dd !important;

    background: #fffdf8 !important;

    color: #4f4266 !important;

    min-height: 44px !important;

    font-weight: 650 !important;

    white-space: normal !important;

    transition:
        background .16s,
        border-color .16s,
        box-shadow .16s;
}

.stButton > button:hover:not(:disabled),
.stFormSubmitButton > button:hover:not(:disabled) {

    border-color: #c0a77d !important;

    background: #fff3df !important;

    color: var(--indigo) !important;

    box-shadow:
        0 5px 15px #47364c0e;
}

.stButton > button[kind="primary"],
.stFormSubmitButton > button[kind="primary"],
[data-testid="stBaseButton-primaryFormSubmit"],
[data-testid="stBaseButton-primary"] {

    background: var(--indigo) !important;

    color: #fffdf9 !important;

    border-color: var(--indigo) !important;
}

.stButton > button[kind="primary"] p,
.stFormSubmitButton > button[kind="primary"] p,
[data-testid="stBaseButton-primary"] p,
[data-testid="stBaseButton-primaryFormSubmit"] p {

    color: #fffdf9 !important;
}

.stButton > button:disabled,
.stFormSubmitButton > button:disabled {

    opacity: .55;
}

[data-testid="stTextInput"] input {

    color: var(--ink) !important;

    background: #fffdf9 !important;
}

[data-testid="stTextInput"]
[data-baseweb="input"]:focus-within {

    border-color: #b18b45 !important;
}

[data-testid="stTextInput"]
[data-baseweb="base-input"]:focus-within {

    border-color: #b18b45 !important;
}


/* ------------------- CHAT INPUT ------------------- */

[data-testid="stChatInput"] {

    background: transparent !important;
}

[data-testid="stChatInput"] > div,
[data-testid="stChatInput"]
[data-baseweb="textarea"] {

    background: #fffdfa !important;

    border-radius: 16px !important;

    border-color: #c8bcd9 !important;

    box-shadow:
        0 8px 22px -19px #392c5077 !important;
}

[data-testid="stChatInput"] textarea {

    color: #252443 !important;

    -webkit-text-fill-color:
        #252443 !important;

    caret-color: #29234e !important;

    background: transparent !important;

    opacity: 1 !important;
}

[data-testid="stChatInput"]
textarea::placeholder {

    color: #6c6178 !important;

    -webkit-text-fill-color:
        #6c6178 !important;

    opacity: 1 !important;
}

[data-testid="stChatInput"]
textarea:disabled {

    -webkit-text-fill-color:
        #6c6178 !important;
}

[data-testid="stChatInput"] button {

    background: #332653 !important;

    color: #fffdfa !important;

    border-radius: 11px !important;
}

[data-testid="stChatInput"] button:disabled {

    opacity: .55 !important;
}

[data-testid="stExpander"] {

    background: #fffdf9 !important;

    border-color: #e2d9ce !important;

    border-radius: 13px !important;
}

[data-testid="stExpander"] summary {

    color: var(--ink) !important;
}


/* ------------------- ACCESSIBILITY ------------------- */

.stApp button:focus-visible,
.stApp a:focus-visible,
.stApp textarea:focus-visible,
.stApp input:focus-visible {

    outline: 3px solid #8e5d19 !important;

    outline-offset: 3px !important;
}

.stApp [data-testid="stColumn"] {

    min-width: 0 !important;
}


/* ------------------- RESPONSIVE ------------------- */

@media(max-width: 760px) {

    [data-testid="stMainBlockContainer"],
    .block-container {

        padding: 1rem .85rem 2rem !important;
    }

    .topbar {

        padding: .15rem 0 .75rem;
    }

    .brandmark {

        width: 41px;

        height: 41px;

        border-radius: 12px;

        font-size: 27px;
    }

    .brandname {

        font-size: 1.7rem;
    }

    .connection {

        font-size: .71rem;

        padding: .38rem .6rem;
    }

    .st-key-support_panel {

        padding: .85rem !important;

        border-radius: 17px !important;
    }

    .st-key-support_panel .side-heading,
    .st-key-support_panel .side-rule {

        display: none !important;
    }

    .support-topics {

        padding: .85rem;
    }

    .support-topic {

        padding: .6rem 0;
    }

    .st-key-chat_surface,
    .st-key-admin_access {

        padding: 1rem !important;

        border-radius: 19px !important;
    }

    .festive-welcome {

        margin: .8rem auto .65rem;

        padding: 1rem 0;
    }

    .festive-welcome .namaste {

        font-size:
            clamp(36px, 8vw, 40px);

        gap: .25em;
    }

    .festive-welcome h2 {

        font-size: 1.22rem;
    }

    .festive-welcome p {

        font-size: .86rem;
    }

    .st-key-chat_bar {

        flex-wrap: wrap !important;
    }

    .chat-heading {

        min-width: 0;
    }

    .avatar {

        width: 38px;

        height: 38px;

        flex: 0 0 38px;

        border-radius: 12px;
    }

    .chat-heading h2 {

        font-size: 1.05rem;
    }

    [class*="st-key-topic_"]
    [data-testid="stButton"] button {

        min-height: 54px !important;

        white-space: normal !important;
    }

    .bubble-wrap {

        max-width: 90%;
    }

    .composer-foot {

        text-align: left;
    }

    .st-key-connection_strip {

        flex-wrap: wrap !important;
    }

    .st-key-chat_surface {

        overflow-wrap: anywhere;
    }

    .staff-banner {

        padding: 1rem 1.15rem;
    }

    .staff-summary {

        padding: .85rem;
    }
}

@media(prefers-reduced-motion: reduce) {

    .typing i {

        animation: none;
    }
}

</style>
"""


# =========================================================
# HTML HELPERS
# =========================================================

def display(markup):

    st.html(markup)


def esc(value):

    return html.escape(
        str(value),
        quote=True,
    )


def notice(text, title=None):

    heading = (
        f"<strong>{esc(title)}</strong>"
        if title
        else ""
    )

    display(
        f'<div class="notice" role="status">'
        f'{heading}{esc(text)}</div>'
    )


def messages_markup(messages, admin=False):

    parts = [
        '<div class="transcript" role="log" '
        'aria-label="Conversation">'
    ]

    for message in messages:

        text = message["text"]

        if text == "[message removed by input_guard]":

            parts.append(
                '<div class="blocked">'
                '⊘ Message blocked for safety'
                '</div>'
            )

            continue

        role = message["role"]

        name = (
            ("Customer" if admin else "You")
            if role == "customer"
            else (
                "Agent"
                if admin
                else f"{STORE_NAME} support"
            )
        )

        avatar = (
            '<span class="msg-avatar" '
            'aria-hidden="true">S</span>'
            if role == "agent"
            else ""
        )

        parts.append(
            f'<div class="message {role}">'
            f'{avatar}'
            f'<div class="bubble-wrap">'
            f'<span class="msg-name">{esc(name)}</span>'
            f'<div class="bubble">{esc(text)}</div>'
            '</div></div>'
        )

    parts.append("</div>")

    return "".join(parts)


def review_card(pending):

    reply = pending["review_reply"]

    display(
        '<section class="review" '
        'aria-label="Refund under review">'

        '<strong>◷ Refund under review</strong>'

        f'<div class="reply-text">{esc(reply)}</div>'

        '<small>'
        'Waiting for human approval. '
        'We’ll update you here.'
        '</small>'

        '</section>'
    )


# =========================================================
# HEALTH MONITOR AND REFUND POLLING
# =========================================================

@st.fragment(run_every="15s")
def health_monitor():

    online = check_health()

    if online != st.session_state.get("online"):

        st.session_state.online = online

        st.rerun()


@st.fragment(run_every="5s")
def poll_refund(
    customer,
    thread,
    agent_count_before,
):

    pending = pending_for(
        customer,
        thread,
    )

    if (
        not pending
        or pending["agent_count_before"] != agent_count_before
    ):

        return

    try:

        saved = get_history(
            customer,
            thread,
        )

        old = st.session_state.chat_cache.get(
            customer,
            {},
        )

        if count_agents(saved) > agent_count_before:

            st.session_state.chat_cache[customer] = {
                "thread": thread,
                "messages": saved,
                "error": "",
                "ready": True,
            }

            reconcile_pending(
                customer,
                thread,
                saved,
            )

            st.rerun()

        elif (
            saved != old.get("messages")
            or old.get("error")
        ):

            st.session_state.chat_cache[customer] = {
                "thread": thread,
                "messages": saved,
                "error": "",
                "ready": True,
            }

            st.rerun()

    except APIError as error:

        if error.status == 404:

            clear_missing(
                customer,
                thread,
            )

            st.rerun()

        else:

            notice(
                "No update yet. "
                "Automatic polling will continue."
            )

    except (
        requests.RequestException,
        ValueError,
    ):

        notice(
            "Connection problem. "
            "Automatic polling will continue."
        )


# =========================================================
# MESSAGE REQUEST HANDLING
# =========================================================

def schedule_message(customer, text):

    text = text.strip()

    if (
        not text
        or len(text) > MAX_CHARS
        or st.session_state.queued_send
    ):

        return

    st.session_state.queued_send = {
        "customer": customer,
        "text": text,
    }

    st.session_state.chat_notices.pop(
        customer,
        None,
    )

    st.rerun()


def perform_send(
    customer,
    thread,
    messages,
    text,
):

    try:

        payload = {
            "customer_id": customer,
            "message": text,
        }

        if thread:

            payload["thread_id"] = thread

        response = api(
            "POST",
            "/chat",
            payload=payload,
        )

        new_thread = response.get("thread_id")

        reply = response.get("reply")

        status = response.get("status")

        if (
            not isinstance(new_thread, str)
            or not new_thread
            or not isinstance(reply, str)
            or status not in (
                "ok",
                "awaiting_approval",
            )
        ):

            raise ValueError("Invalid chat response")

        enqueue(
            "set_thread",
            customer=customer,
            thread=new_thread,
        )

        optimistic = [
            *messages,
            {
                "role": "customer",
                "text": text,
            }
        ]

        if status == "awaiting_approval":

            enqueue(
                "put_pending",
                entry={
                    "customer_id": customer,
                    "thread_id": new_thread,
                    "agent_count_before": count_agents(messages),
                    "review_reply": reply,
                    "decision_sent": False,
                },
            )

        else:

            optimistic.append({
                "role": "agent",
                "text": reply,
            })

        st.session_state.chat_cache[customer] = {
            "thread": new_thread,
            "messages": optimistic,
            "error": "",
            "ready": True,
        }

        history_sync(
            customer,
            new_thread,
        )

    except APIError as error:

        if error.status == 404 and thread:

            clear_missing(customer, thread)

            st.session_state.chat_notices[customer] = (
                "Previous chat not found. "
                "Send your message in a new conversation."
            )

        elif error.status == 429:

            st.session_state.chat_notices[customer] = (
                "Demo ki message limit ho gayi hai. Thodi der baad try karein."
            )

        else:

            st.session_state.chat_notices[customer] = (
                f"Message not confirmed (HTTP {error.status}). "
                "Check conversation history before retrying."
            )

            if thread:

                st.session_state.chat_cache[customer][
                    "ready"
                ] = False

                st.session_state.chat_cache[customer][
                    "error"
                ] = "Refresh conversation history."

    except (
        requests.RequestException,
        ValueError,
        AttributeError,
    ):

        st.session_state.chat_notices[customer] = (
            "Message delivery could not be confirmed. "
            "Check the connection and history before retrying."
        )

        if thread:

            st.session_state.chat_cache[customer][
                "ready"
            ] = False

            st.session_state.chat_cache[customer][
                "error"
            ] = "Refresh conversation history."

    finally:

        st.session_state.queued_send = None

    st.rerun()


# =========================================================
# CONNECTION ERROR COMPONENT
# =========================================================

def connection_strip(customer):

    with st.container(
        key="connection_strip",
        horizontal=True,
        gap="small",
        vertical_alignment="center",
    ):

        display(
            '<div class="offline-inline" role="status">'

            + (
                '<span><strong>Support is offline.</strong> '
                if customer
                else '<span><strong>Backend offline.</strong> '
            )

            + (
                'Support is temporarily unavailable.'
                if customer
                else 'Start your FastAPI server, then retry.'
            )

            + '</span></div>'
        )

        if st.button(
            "Retry connection",
            key="retry_backend",
        ):

            check_health.clear()

            st.rerun()


# =========================================================
# CUSTOMER HELP CENTRE
# =========================================================

def customer_page():

    customer = st.session_state.store["guest_id"]

    busy = st.session_state.queued_send is not None

    side, main = st.columns(
        [1.04, 2.65],
        gap="medium",
    )

    # LEFT PANEL

    with side:

        with st.container(key="support_panel"):

            display(
                '<div class="side-heading">'

                '<span class="kicker">CUSTOMER CARE</span>'

                '<h1>Support,<br>'
                '<span>made simple.</span></h1>'

                '<p>Orders, returns and refunds — '
                'in one place.</p>'

                '</div>'

                '<div class="side-rule"></div>'
            )

            display(
                '<section class="support-topics" '
                'aria-label="Support topics">'

                '<h2>Here to help</h2>'

                '<div class="support-topic">'

                '<span class="topic-icon topic-gold" '
                'aria-hidden="true">→</span>'

                '<div>'

                '<strong>Orders &amp; delivery</strong>'

                '<small>Track a package or ask about '
                'shipping.</small>'

                '</div></div>'

                '<div class="support-topic">'

                '<span class="topic-icon topic-pink" '
                'aria-hidden="true">↺</span>'

                '<div>'

                '<strong>Returns &amp; refunds</strong>'

                '<small>Get help with eligibility '
                'and damaged items.</small>'

                '</div></div>'

                '<div class="support-topic">'

                '<span class="topic-icon topic-teal" '
                'aria-hidden="true">♡</span>'

                '<div>'

                '<strong>Human review</strong>'

                '<small>Some refunds need a team '
                'decision.</small>'

                '</div></div>'

                '</section>'
            )

            display(
                '<div class="guide language-guide">'

                '<div>'

                '<strong>Your language, your way</strong>'

                'English · Hindi · Hinglish'

                '</div></div>'
            )

    # LOAD CONVERSATION

    thread = st.session_state.store["threads"].get(
        customer
    )

    cache = st.session_state.chat_cache.get(
        customer
    )

    if (
        cache is None
        or cache.get("thread") != thread
    ):

        with st.spinner(
            "Loading conversation…"
        ):

            history_sync(
                customer,
                thread,
            )

        if st.session_state.storage_commands:

            st.rerun()

    cache = st.session_state.chat_cache.get(
        customer,
        {},
    )

    thread = st.session_state.store["threads"].get(
        customer
    )

    history = cache.get(
        "messages",
        [],
    )

    pending = pending_for(
        customer,
        thread,
    )

    queued = st.session_state.queued_send

    sending = bool(
        queued
        and queued["customer"] == customer
    )

    started = bool(
        history
        or pending
        or sending
    )

    unavailable = (
        not st.session_state.online
        or bool(pending)
        or sending
        or not cache.get("ready", False)
    )

    # MAIN CHAT PANEL

    with main:

        with st.container(
            key="chat_surface"
        ):

            # HEADER

            with st.container(
                key="chat_bar",
                horizontal=True,
                gap="small",
                vertical_alignment="center",
            ):

                heading = f"{STORE_NAME} Support"

                subtitle = (
                    "Guest conversation"
                    if started
                    else "Customer care"
                )

                display(
                    '<div class="chat-heading">'

                    '<span class="avatar" '
                    'aria-hidden="true">S.</span>'

                    f'<div><h2>{esc(heading)}</h2>'

                    f'<p>{esc(subtitle)}</p>'

                    '</div></div>'
                )

                if st.button(
                    "New chat",
                    icon=":material/add:",
                    key=f"new_chat_{customer}",
                    disabled=(
                        not thread
                        or bool(pending)
                        or busy
                    ),
                    help=(
                        "Start a new conversation. "
                        "Pending refunds must finish first."
                    ),
                ):

                    enqueue(
                        "clear_thread",
                        customer=customer,
                        thread=thread,
                    )

                    st.session_state.chat_cache[customer] = {
                        "thread": None,
                        "messages": [],
                        "error": "",
                        "ready": True,
                    }

                    st.session_state.chat_notices.pop(
                        customer,
                        None,
                    )

                    st.rerun()

            # CONNECTION STATUS

            if not st.session_state.online:

                connection_strip(
                    customer=True
                )

            # WELCOME HERO

            if not started and cache.get("ready"):

                display(
                    '<div class="welcome festive-welcome">'

                    '<h1 class="namaste">'

                    '<span class="namaste-word">'
                    'Namaste!'
                    '</span>'

                    '<span class="namaste-emoji" '
                    'aria-hidden="true">🙏</span>'

                    '</h1>'

                    '<h2>Aapki kya madad karein?</h2>'

                    '<p>Ask about your order, a return '
                    'or anything else. '
                    'We’re here to help.</p>'

                    '</div>'
                )

            # DISPLAY EXISTING MESSAGES

            if history or sending:

                visible = list(history)

                if sending:

                    visible.append({
                        "role": "customer",
                        "text": queued["text"],
                    })

                display(
                    messages_markup(visible)
                )

            # TYPING ANIMATION

            if sending:

                display(
                    '<div class="typing" role="status">'

                    '<i></i><i></i><i></i>'

                    'Preparing your reply…'

                    '</div>'
                )

            # REFUND REVIEW

            if pending:

                review_card(
                    pending
                )

                poll_refund(
                    customer,
                    pending["thread_id"],
                    pending["agent_count_before"],
                )

            # SUGGESTED QUESTIONS

            elif not started and cache.get("ready"):

                display(
                    '<div class="quick-label">'

                    'What can we help with?'

                    '</div>'
                )

                icons = (
                    ":material/local_shipping:",
                    ":material/assignment_return:",
                    ":material/currency_rupee:",
                    ":material/support_agent:",
                )

                for i in range(
                    0,
                    len(QUICK_PROMPTS),
                    2,
                ):

                    cols = st.columns(
                        2,
                        gap="small",
                    )

                    for j, col in enumerate(cols):

                        index = i + j

                        prompt = QUICK_PROMPTS[index]

                        with col:

                            with st.container(
                                key=f"topic_{index}"
                            ):

                                if st.button(
                                    QUICK_LABELS[index],
                                    icon=icons[index],
                                    help=prompt,
                                    key=f"quick_{customer}_{index}",
                                    use_container_width=True,
                                    disabled=unavailable,
                                ):

                                    schedule_message(
                                        customer,
                                        prompt,
                                    )

            # HISTORY ERROR

            if cache.get("error") and not pending:

                notice(
                    cache["error"]
                )

                if st.button(
                    "Refresh conversation",
                    key=f"refresh_{customer}",
                    disabled=sending,
                ):

                    history_sync(
                        customer,
                        thread,
                    )

                    st.rerun()

            if st.session_state.chat_notices.get(
                customer
            ):

                notice(
                    st.session_state.chat_notices[customer]
                )

            # CHAT COMPOSER

            placeholder = (
                "Support is offline…"
                if not st.session_state.online

                else "Waiting for refund review…"
                if pending

                else "Preparing your reply…"
                if sending

                else "Ask about your order, returns or refunds…"
            )

            text = st.chat_input(
                placeholder,
                max_chars=MAX_CHARS,
                key=f"message_{customer}",
                disabled=unavailable,
            )

            display(
                '<div class="chat-foot composer-foot">'

                'Never share passwords, OTPs '
                'or payment card details.'

                '</div>'
            )

            if text:

                schedule_message(
                    customer,
                    text,
                )

            if sending:

                perform_send(
                    customer,
                    thread,
                    history,
                    queued["text"],
                )


# =========================================================
# ADMIN REFUND DECISION CARD
# =========================================================

def render_refund(pending, admin_key):

    key = review_key(pending)

    thread = pending["thread_id"]

    customer = pending["customer_id"]

    baseline = pending["agent_count_before"]

    outcome = st.session_state.admin_results.get(
        key
    )

    with st.container(
        border=True,
        key=f"refund_card_{key}",
    ):

        display(
            '<div class="admin-card">'

            '<h3>Refund request</h3>'

            f'<p>Customer: {esc(customer)}</p>'

            f'<p>Thread: {esc(thread)}</p>'

            '</div>'
        )

        loaded = False

        history = []

        # LOAD CONVERSATION

        if outcome:

            history = outcome.get(
                "history",
                [],
            )

        else:

            try:

                history = get_history(
                    customer,
                    thread,
                )

                loaded = True

                if count_agents(history) > baseline:

                    st.session_state.admin_results[key] = {
                        "pending": pending,
                        "history": history,
                        "status": "closed",
                        "reply": (
                            "A newer agent reply is already "
                            "in history. Removed from local queue."
                        ),
                    }

                    enqueue(
                        "remove_pending",
                        thread=thread,
                        before=baseline,
                    )

                    st.rerun()

            except APIError as error:

                if error.status == 404:

                    st.session_state.admin_results[key] = {
                        "pending": pending,
                        "history": [],
                        "status": "closed",
                        "reply": (
                            "Conversation not found or not "
                            "owned by customer (404). "
                            "Removed from local queue."
                        ),
                    }

                    enqueue(
                        "clear_thread",
                        customer=customer,
                        thread=thread,
                    )

                    enqueue(
                        "remove_pending",
                        thread=thread,
                        before=baseline,
                    )

                    st.rerun()

                notice(
                    f"Conversation could not be loaded "
                    f"(HTTP {error.status}). "
                    "Refresh before deciding."
                )

            except (
                requests.RequestException,
                ValueError,
            ):

                notice(
                    "Conversation could not be loaded. "
                    "Refresh before deciding."
                )

        # CUSTOMER CONVERSATION

        with st.expander(
            "View conversation",
            expanded=True,
        ):

            if history:

                display(
                    messages_markup(
                        history,
                        admin=True,
                    )
                )

            elif loaded:

                st.caption(
                    "No messages saved in history."
                )

            if pending["review_reply"]:

                display(
                    '<div class="review">'

                    '<strong>Request awaiting review</strong>'

                    '<div class="reply-text">'

                    f'{esc(pending["review_reply"])}'

                    '</div></div>'
                )

        # DISPLAY COMPLETED DECISION

        if outcome:

            status = outcome["status"]

            style = (
                status.lower()
                if status.lower() in (
                    "approved",
                    "rejected",
                )
                else "neutral"
            )

            display(
                f'<div class="decision {style}" '
                'role="status">'

                f'<strong>{esc(status.title())}</strong>'

                '<div class="reply-text">'

                f'{esc(outcome["reply"])}'

                '</div></div>'
            )

            return

        # ERROR AND PERMISSION STATE

        error = st.session_state.admin_errors.get(
            key
        )

        if error:

            notice(
                error
            )

        disabled = (
            not admin_key
            or not loaded
            or not st.session_state.online
        )

        confirmation = st.session_state.admin_confirm.get(
            key
        )

        # APPROVAL / REJECTION CONFIRMATION

        if confirmation is not None:

            label = (
                "approval"
                if confirmation
                else "rejection"
            )

            notice(
                f"Send this decision to the backend "
                f"for {customer}?",
                f"Confirm {label}?",
            )

            cancel, confirm = st.columns(
                2
            )

            if cancel.button(
                "Cancel",
                key=f"cancel_{key}",
                use_container_width=True,
            ):

                st.session_state.admin_confirm.pop(
                    key,
                    None,
                )

                st.rerun()

            if confirm.button(
                f"Confirm {label}",
                key=f"confirm_{key}",
                type="primary",
                use_container_width=True,
                disabled=disabled,
            ):

                with st.spinner(
                    "Submitting decision…"
                ):

                    try:

                        result = api(
                            "POST",

                            "/admin/refunds/"
                            + quote(thread, safe="")
                            + "/decision",

                            payload={
                                "approved": confirmation
                            },

                            headers={
                                "x-admin-key": admin_key
                            },
                        )

                        status = result.get(
                            "refund_status"
                        )

                        reply = result.get(
                            "reply"
                        )

                        if (
                            not isinstance(status, str)
                            or not isinstance(reply, str)
                        ):

                            raise ValueError(
                                "Invalid decision response"
                            )

                        st.session_state.admin_results[key] = {
                            "pending": pending,
                            "history": history,
                            "status": status,
                            "reply": reply,
                        }

                        enqueue(
                            "decision_sent",
                            thread=thread,
                            before=baseline,
                        )

                        st.session_state.admin_confirm.pop(
                            key,
                            None,
                        )

                        st.session_state.admin_errors.pop(
                            key,
                            None,
                        )

                    except APIError as exc:

                        if exc.status == 401:

                            st.session_state.admin_errors[key] = (
                                "Incorrect admin key (401). "
                                "Try again."
                            )

                        elif exc.status == 409:

                            st.session_state.admin_results[key] = {
                                "pending": pending,
                                "history": history,
                                "status": "closed",
                                "reply": (
                                    "Nothing is pending on this "
                                    "thread (409). "
                                    "Local queue updated."
                                ),
                            }

                            enqueue(
                                "decision_sent",
                                thread=thread,
                                before=baseline,
                            )

                            st.session_state.admin_confirm.pop(
                                key,
                                None,
                            )

                            st.session_state.admin_errors.pop(
                                key,
                                None,
                            )

                        else:

                            st.session_state.admin_errors[key] = (
                                f"Decision not confirmed "
                                f"(HTTP {exc.status})."
                            )

                    except (
                        requests.RequestException,
                        ValueError,
                        AttributeError,
                    ):

                        st.session_state.admin_errors[key] = (
                            "Decision could not be confirmed. "
                            "Check connection."
                        )

                st.rerun()

        # APPROVE AND REJECT ACTIONS

        else:

            reject, approve = st.columns(
                2
            )

            if reject.button(
                "Reject",
                key=f"reject_{key}",
                use_container_width=True,
                disabled=disabled,
            ):

                st.session_state.admin_confirm[key] = (
                    False
                )

                st.rerun()

            if approve.button(
                "Approve",
                key=f"approve_{key}",
                type="primary",
                use_container_width=True,
                disabled=disabled,
            ):

                st.session_state.admin_confirm[key] = (
                    True
                )

                st.rerun()


# =========================================================
# STAFF CONSOLE AND APPROVAL REQUESTS
# =========================================================

def admin_page():

    results = st.session_state.admin_results

    pending_cards = [
        p
        for p in st.session_state.store["pending"]
        if not p["decision_sent"]
        and review_key(p) not in results
    ]

    completed_cards = [
        item["pending"]
        for item in reversed(list(results.values()))
    ]

    # DASHBOARD HEADER

    display(
        '<section class="staff-banner">'

        '<h1>Staff console</h1>'

        '<p>Review refund requests, inspect conversations '
        'and record decisions.</p>'

        '</section>'
    )

    if not st.session_state.online:

        connection_strip(
            customer=False
        )

    # LIVE COUNTS FROM BROWSER-LOCAL QUEUE

    pending_col, completed_col = st.columns(
        2,
        gap="small",
    )

    with pending_col:

        display(
            '<div class="staff-summary pending">'

            f'<strong>{len(pending_cards)}</strong>'

            '<span>Pending approvals in this browser</span>'

            '</div>'
        )

    with completed_col:

        display(
            '<div class="staff-summary completed">'

            f'<strong>{len(completed_cards)}</strong>'

            '<span>Reviewed in this staff session</span>'

            '</div>'
        )

    side, body = st.columns(
        [1, 2.6],
        gap="large",
    )

    # STAFF ACCESS PANEL

    with side:

        with st.container(
            key="admin_access"
        ):

            display(
                '<div class="access-title">'
                'Staff access'
                '</div>'

                '<div class="access-note">'
                'Enter the admin key to submit refund '
                'decisions to the backend.'
                '</div>'
            )

            with st.form(
                "admin_key_form",
                border=False,
            ):

                key_input = st.text_input(
                    "Admin key",
                    type="password",
                    key="admin_key_input",
                    placeholder="Enter admin key",
                )

                submitted = st.form_submit_button(
                    "Use key",
                    type="primary",
                    use_container_width=True,
                )

            if submitted:

                st.session_state["admin_secret"] = (
                    key_input
                )

            admin_key = st.session_state.get(
                "admin_secret",
                "",
            )

            display(
                '<div class="chat-foot">'

                + (
                    "Key entered. The backend verifies "
                    "it on submission."
                    if admin_key
                    else "Enter your key to enable decisions."
                )

                + ' The key stays in session memory only.'

                '</div>'
            )

        display(
            '<div class="guide">'

            '<div>'

            '<strong>Queue scope</strong>'

            'Only refund requests recorded in this '
            'browser are shown. '

            'The backend does not provide a '
            'global approvals list.'

            '</div></div>'
        )

        if st.button(
            "Refresh requests",
            use_container_width=True,
        ):

            st.rerun()

    # APPROVAL WORKSPACE

    with body:

        with st.container(
            key="staff_workspace"
        ):

            # LATEST DECISION

            if results:

                latest = next(
                    reversed(results.values())
                )

                status = latest["status"]

                style = (
                    status.lower()
                    if status.lower() in (
                        "approved",
                        "rejected",
                    )
                    else "neutral"
                )

                display(
                    f'<div class="decision {style} staff-latest" '
                    'role="status">'

                    '<strong>Latest result · '

                    f'{esc(status.title())}'

                    '</strong>'

                    '<div class="reply-text">'

                    f'{esc(latest["reply"])}'

                    '</div></div>'
                )

            # REQUESTS AND HISTORY TABS

            requests_tab, history_tab = st.tabs([
                f"Pending approvals ({len(pending_cards)})",
                f"Decision history ({len(completed_cards)})",
            ])

            def render_cards(cards):

                for i in range(
                    0,
                    len(cards),
                    2,
                ):

                    batch = cards[
                        i:i + 2
                    ]

                    if len(batch) == 1:

                        render_refund(
                            batch[0],
                            admin_key,
                        )

                    else:

                        cols = st.columns(
                            2,
                            gap="medium",
                        )

                        for card, col in zip(
                            batch,
                            cols,
                        ):

                            with col:

                                render_refund(
                                    card,
                                    admin_key,
                                )

            # PENDING REQUESTS TAB

            with requests_tab:

                if pending_cards:

                    render_cards(
                        pending_cards
                    )

                else:

                    display(
                        '<div class="queue-empty">'

                        '<div>'

                        '<div style="font-size:2rem;'
                        'color:#8c719c">▤</div>'

                        '<h3>No approvals pending</h3>'

                        '<p>Refund requests that require '
                        'human review will appear here.</p>'

                        '</div></div>'
                    )

            # DECISION HISTORY TAB

            with history_tab:

                if completed_cards:

                    render_cards(
                        completed_cards
                    )

                else:

                    display(
                        '<div class="queue-empty">'

                        '<div>'

                        '<div style="font-size:2rem;'
                        'color:#8c719c">◷</div>'

                        '<h3>No decisions recorded yet</h3>'

                        '<p>Completed reviews in this staff '
                        'session will appear here.</p>'

                        '</div></div>'
                    )


# =========================================================
# APPLICATION ENTRY POINT
# =========================================================

initialize()

customer_route = st.Page(
    customer_page,
    title="Customer Help Centre",
    default=True,
)

admin_route = st.Page(
    admin_page,
    title="Staff Approvals",
    url_path="admin",
)

selected = st.navigation(
    [
        customer_route,
        admin_route,
    ],
    position="hidden",
)

display(
    CSS
)

synchronize_browser()

st.session_state.online = check_health()

online = st.session_state.online

status_text = (
    "Online"
    if online
    else "Offline"
)

dot_class = (
    "dot"
    if online
    else "dot offline"
)


# =========================================================
# GLOBAL BRAND HEADER
# =========================================================

display(
    '<header class="topbar">'

    '<div class="brand">'

    '<span class="brandmark" '
    'aria-hidden="true">S.</span>'

    '<div>'

    f'<div class="brandname">'
    f'{esc(STORE_NAME)}<b>.</b></div>'

    '<div class="brandsub">'

    + (
        'Staff Workspace'
        if selected.url_path == "admin"
        else 'Help Centre'
    )

    + '</div></div></div>'

    '<div class="connection" role="status">'

    f'<span class="{dot_class}"></span>'

    f'{status_text}'

    '</div>'

    '</header>'
)


# =========================================================
# CUSTOMER AND ADMIN NAVIGATION
# =========================================================

with st.container(
    key="nav_row",
    horizontal=True,
    gap="small",
):

    st.page_link(
        customer_route,
        label="Help Centre",
        icon=":material/chat:",
        disabled=bool(
            st.session_state.queued_send
        ),
    )

    st.page_link(
        admin_route,
        label="Staff · Approvals",
        icon=":material/shield:",
        disabled=bool(
            st.session_state.queued_send
        ),
    )


# =========================================================
# HEALTH MONITOR
# =========================================================

health_monitor()


# =========================================================
# WAIT FOR BROWSER SESSION
# =========================================================

if not st.session_state.storage_ready:

    st.caption(
        "Loading your conversation…"
    )

    st.stop()


if not st.session_state.storage_available:

    notice(
        "Your browser is not saving this chat. "
        "Refreshing the page may start a new conversation.",
        "Session-only chat",
    )


# =========================================================
# RUN CURRENT PAGE
# =========================================================

selected.run()