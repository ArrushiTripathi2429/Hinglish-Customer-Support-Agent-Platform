import copy
import html
import os
import uuid
from urllib.parse import quote

import requests
import streamlit as st


# ============================================================
# CONFIGURATION
# ============================================================

st.set_page_config(
    page_title="Saath | Customer Support",
    page_icon="🛍️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

STORE_NAME = "Saath"

API_URL = os.environ.get(
    "SUPPORT_API_URL",
    "http://127.0.0.1:8000"
).rstrip("/")

CUSTOMERS = ("CUST-1", "CUST-2")

MAX_CHARS = 4000

QUICK_LABELS = (
    "Track order ORD-5005",
    "What is the return policy?",
    "Refund for damaged order ORD-5001",
    "Speak to a human",
)

QUICK_PROMPTS = (
    "Mera order ORD-5005 kahan hai?",
    "Return kitne din me kar sakte hain?",
    "ORD-5001 damaged aaya hai, refund chahiye",
    "Mujhe insaan se baat karni hai",
)


# ============================================================
# BROWSER LOCAL STORAGE
# ============================================================

BROWSER_JS = r"""
export default function(component) {
    const { data, parentElement, setStateValue } = component;
    const node = parentElement.querySelector("#saath-storage-bridge");
    const key = "saath-support:streamlit:v1";
    let available = true;

    function read() {
        try {
            const saved = JSON.parse(
                window.localStorage.getItem(key) || "{}"
            );

            return {
                threads: saved.threads &&
                    typeof saved.threads === "object"
                    ? saved.threads : {},

                pending: Array.isArray(saved.pending)
                    ? saved.pending : []
            };

        } catch (_) {
            available = false;

            return node._fallback || {
                threads: {},
                pending: []
            };
        }
    }

    function apply(state, cmd) {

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
                p => p.thread_id === cmd.thread &&
                     p.agent_count_before === cmd.before
                    ? {...p, decision_sent: true}
                    : p
            );
        }
    }

    const commands = Array.isArray(data?.commands)
        ? data.commands : [];

    const state = read();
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

    window.addEventListener("storage", listener);

    return () => {
        window.removeEventListener("storage", listener);
    };
}
"""

if not hasattr(st.components, "v2"):
    st.error(
        "Please update Streamlit using: "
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


# ============================================================
# SESSION STATE
# ============================================================

def empty_store():
    return {
        "threads": {},
        "pending": []
    }


def normalize_store(raw):

    result = empty_store()

    if not isinstance(raw, dict):
        return result

    threads = raw.get("threads", {})

    if isinstance(threads, dict):

        result["threads"] = {
            customer: thread
            for customer, thread in threads.items()
            if customer in CUSTOMERS
            and isinstance(thread, str)
            and thread
        }

    if isinstance(raw.get("pending"), list):

        for rec in raw["pending"]:

            if (
                isinstance(rec, dict)
                and rec.get("customer_id") in CUSTOMERS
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
        "chat_customer": CUSTOMERS[0],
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
        data={"commands": commands},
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

    for command in remaining:
        apply_command(fresh, command)

    st.session_state.store = fresh
    st.session_state.storage_commands = remaining
    st.session_state.storage_ready = True

    st.session_state.storage_available = snapshot.get(
        "available", True
    )


def enqueue(op, **kwargs):

    command = {
        "id": uuid.uuid4().hex,
        "op": op,
        **kwargs
    }

    apply_command(st.session_state.store, command)

    st.session_state.storage_commands = [
        *st.session_state.storage_commands,
        command
    ]


def pending_for(customer, thread):

    return next(
        (
            p for p in st.session_state.store["pending"]
            if p["customer_id"] == customer
            and p["thread_id"] == thread
        ),
        None
    )


def review_key(pending):

    return (
        f'{pending["thread_id"]}:'
        f'{pending["agent_count_before"]}'
    )


# ============================================================
# FASTAPI COMMUNICATION
# ============================================================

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
    timeout=90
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
            timeout=4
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

    pending = pending_for(customer, thread)

    if (
        pending
        and count_agents(messages) > pending["agent_count_before"]
    ):

        enqueue(
            "remove_pending",
            thread=thread,
            before=pending["agent_count_before"]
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
        thread=thread
    )

    enqueue(
        "remove_pending",
        thread=thread
    )

    st.session_state.chat_cache[customer] = {
        "thread": None,
        "messages": [],
        "error": "",
        "ready": True
    }

    st.session_state.chat_notices[customer] = (
        "Previous chat not found. Start a new conversation."
    )


def history_sync(customer, thread):

    cache = st.session_state.chat_cache.get(customer, {})

    if not thread:

        st.session_state.chat_cache[customer] = {
            "thread": None,
            "messages": [],
            "error": "",
            "ready": True
        }

        return

    try:

        messages = get_history(customer, thread)

        st.session_state.chat_cache[customer] = {
            "thread": thread,
            "messages": messages,
            "error": "",
            "ready": True
        }

        reconcile_pending(customer, thread, messages)

    except APIError as error:

        if error.status == 404:
            clear_missing(customer, thread)
            return

        st.session_state.chat_cache[customer] = {
            "thread": thread,

            "messages": (
                cache.get("messages", [])
                if cache.get("thread") == thread else []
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
                if cache.get("thread") == thread else []
            ),

            "error": (
                "Could not load conversation. "
                "Check your connection."
            ),

            "ready": False,
        }


# ============================================================
# PREMIUM FRONTEND CSS
# ============================================================

CSS = """
<style>

:root {
    --ink: #25243b;
    --indigo: #292641;
    --gold: #edc98b;
    --gold-dark: #91601f;
    --paper: #fffdf9;
    --muted: #706b78;
    --line: #e6dfd4;
}


/* ----------------------------------------------------------
   GLOBAL BACKGROUND
---------------------------------------------------------- */

.stApp,
[data-testid="stAppViewContainer"] {

    background:
        radial-gradient(
            ellipse at 93% 4%,
            #eee1cb 0%,
            transparent 43%
        ),
        radial-gradient(
            ellipse at 2% 96%,
            #e6e4ef 0%,
            transparent 42%
        ),
        #f7f4ee !important;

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
        system-ui,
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


/* ----------------------------------------------------------
   BRAND HEADER
---------------------------------------------------------- */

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

    width: 48px;
    height: 48px;

    border-radius: 15px;

    display: grid;
    place-items: center;

    background: var(--indigo);
    color: #f1c37b;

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


/* ----------------------------------------------------------
   BACKEND STATUS
---------------------------------------------------------- */

.connection {

    display: flex;
    align-items: center;
    gap: 8px;

    white-space: nowrap;

    color: #56485e;
    font-size: .79rem;
    font-weight: 650;

    padding: .48rem .8rem;

    border: 1px solid #dcd4c8;

    background: #fffbf4be;
    border-radius: 40px;
}

.dot {

    width: 8px;
    height: 8px;

    border-radius: 50%;
    background: #dda748;

    box-shadow: 0 0 0 4px #f6e6c4;
}

.dot.offline {

    background: #817888;
    box-shadow: none;
}


/* ----------------------------------------------------------
   NAVIGATION
---------------------------------------------------------- */

.st-key-nav_row {

    gap: .4rem !important;
    padding-bottom: .25rem;
}

[data-testid="stPageLink"] a {

    display: flex;
    gap: .42rem;
    align-items: center;

    padding: .52rem .85rem !important;

    border-radius: 9px !important;
    border: 1px solid transparent !important;

    background: transparent !important;
    color: #655e70 !important;

    font-weight: 650 !important;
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

    border-color: #ded6e4 !important;
}


/* ----------------------------------------------------------
   INDIGO EDITORIAL SUPPORT PANEL
---------------------------------------------------------- */

.st-key-support_panel {

    position: relative;
    overflow: hidden;
    isolation: isolate;

    background:
        radial-gradient(
            ellipse at 105% 8%,
            #65557566,
            transparent 65%
        ),
        linear-gradient(
            160deg,
            #34304e,
            #24223a 78%
        ) !important;

    padding: 1.65rem !important;

    border: 1px solid #48425b !important;
    border-radius: 25px !important;

    box-shadow: 0 20px 50px -30px #29243f80 !important;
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

    color: #a16b25;

    font-size: .71rem;
    font-weight: 700;
    letter-spacing: .11em;
}

.side-heading .kicker {

    color: #efc07d;
}

.side-heading h1 {

    font-family:
        Georgia,
        "Noto Serif Devanagari",
        serif !important;

    font-size: clamp(2.35rem, 3vw, 3.25rem);

    font-weight: normal;
    line-height: 1.08;

    letter-spacing: -.055em;

    margin: .85rem 0 1.1rem;

    color: #fff8ec !important;
}

.side-heading h1 span {

    color: #edc98b;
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


/* ----------------------------------------------------------
   CUSTOMER SELECTOR CARD
---------------------------------------------------------- */

.st-key-demo_card {

    background: #fffcf40c !important;

    border: 1px solid #ffffff27 !important;
    border-radius: 16px !important;

    padding: 1rem !important;

    box-shadow: inset 0 1px 0 #ffffff0e !important;
}

.demo-title {

    font-size: .9rem;
    font-weight: 720;

    color: var(--ink);

    margin: 0;
}

.demo-note {

    font-size: .78rem;

    color: var(--muted);

    line-height: 1.42;

    margin: .2rem 0 .3rem;
}

.st-key-support_panel .demo-title {

    color: #fff9ee;
}

.st-key-support_panel .demo-note,
.st-key-support_panel .chat-foot {

    color: #c8bfd2;
}


/* ----------------------------------------------------------
   SUPPORT DETAILS
---------------------------------------------------------- */

.guide {

    display: flex;

    align-items: flex-start;
    gap: .7rem;

    padding: .8rem .05rem;

    border-top: 1px solid var(--line);

    color: var(--muted);

    font-size: .8rem;
    line-height: 1.45;
}

.guide strong {

    display: block;

    font-size: .86rem;
    font-weight: 680;

    color: #4d435e;

    margin-bottom: 3px;
}

.st-key-support_panel .guide {

    display: block;

    border-color: #ffffff22;
    color: #c7bfd3;
}

.st-key-support_panel .guide strong {

    color: #fff7e9;
}

.guide-icon,
.welcome-icon {

    display: none !important;
}


/* ----------------------------------------------------------
   MAIN CHAT SURFACE
---------------------------------------------------------- */

.st-key-chat_surface,
.st-key-admin_access {

    background: #fffcf7e8 !important;

    border: 1px solid #e1d9cc !important;

    border-radius: 25px !important;

    box-shadow:
        0 18px 60px -30px #352b4d40,
        inset 0 1px 0 #ffffff !important;

    padding: 1.2rem 1.55rem !important;
}

.st-key-chat_surface {

    background: #fffdf9e8 !important;
    border-color: #e6ded3 !important;
}

.chat-heading {

    display: flex;
    align-items: center;

    gap: 13px;

    border-bottom: 1px solid #e9e2d7;

    padding: .05rem .05rem .95rem;
}

.avatar {

    background: #ede7f2;
    color: #443557;

    display: grid;
    place-items: center;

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

.chat-heading .chat-language {

    margin-left: auto;

    border: 1px solid #e7dfd2;
    border-radius: 30px;

    color: #655c71;

    font-size: .71rem;
    font-weight: 600;

    padding: .35rem .65rem;

    white-space: nowrap;
}


/* ----------------------------------------------------------
   MINIMAL WELCOME SECTION
---------------------------------------------------------- */

.welcome {

    max-width: 640px;

    margin: 2.15rem auto 1.65rem;

    padding: .6rem 0 1.15rem;

    text-align: center;
}

.welcome-tag {

    color: #986323;

    font-size: 1.12rem;
    font-weight: 650;

    margin-bottom: .8rem;
}

.welcome h2 {

    font-family:
        Georgia,
        "Noto Serif Devanagari",
        serif;

    font-size: clamp(2.1rem, 3.7vw, 3.5rem);

    color: #29263f !important;

    font-weight: normal;

    line-height: 1.08;
    letter-spacing: -.05em;

    margin: 0 0 .75rem;
}

.welcome p {

    font-size: .93rem;

    color: #706b78 !important;

    line-height: 1.6;

    margin: 0 auto;

    max-width: 460px;
}


/* ----------------------------------------------------------
   SUGGESTED QUESTIONS
---------------------------------------------------------- */

.quick-label {

    font-size: .85rem;
    font-weight: 650;

    color: #655e71;

    margin: .35rem 0 0;
}

[class*="st-key-quick_"] button {

    min-height: 54px !important;

    text-align: left !important;
    justify-content: flex-start !important;

    padding: .72rem 1rem !important;

    border-radius: 13px !important;

    border: 1px solid #e5ddd2 !important;

    background: #fffdf9 !important;
    color: #403653 !important;

    box-shadow: 0 3px 8px #44344f08;
}

[class*="st-key-quick_"] button
[data-testid="stMarkdownContainer"] {

    text-align: left !important;
}

[class*="st-key-quick_"] button::after {

    content: "";

    flex: 0 0 7px;

    width: 7px;
    height: 7px;

    margin-left: auto;

    border-top: 1.5px solid #aa742b;
    border-right: 1.5px solid #aa742b;

    transform: rotate(45deg);
}

[class*="st-key-quick_"] button > div {

    flex: 1;

    text-align: left !important;
}

[class*="st-key-quick_"] button p {

    text-align: left !important;
}

[class*="st-key-quick_"] button:disabled {

    opacity: .6 !important;

    box-shadow: none !important;
}


/* ----------------------------------------------------------
   CONVERSATION BUBBLES
---------------------------------------------------------- */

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

    width: 32px;
    height: 32px;
    flex: 0 0 32px;

    display: grid;
    place-items: center;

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

    font-size: .71rem;
    color: #756b80;

    margin: 0 0 5px;

    font-weight: 550;
}

.customer .msg-name {

    text-align: right;
}

.bubble {

    white-space: pre-wrap;
    overflow-wrap: anywhere;

    background: #f0ebe3;

    border: 1px solid #e6ded2;

    color: var(--ink);

    border-radius: 16px 16px 16px 5px;

    padding: .78rem 1rem;

    font-size: .94rem;
    line-height: 1.65;
}

.customer .bubble {

    background: var(--indigo);
    color: #fffaf1;

    border-color: var(--indigo);

    border-radius: 16px 16px 5px 16px;
}

.blocked {

    font-size: .76rem;

    color: #7b7085;

    text-align: center;

    padding: .3rem;
}


/* ----------------------------------------------------------
   TYPING ANIMATION
---------------------------------------------------------- */

.typing {

    display: flex;
    align-items: center;

    gap: 7px;

    color: #6b5d7c;

    font-size: .85rem;

    background: #f2ede5;

    padding: .7rem .85rem;

    width: fit-content;

    border-radius: 12px;
}

.typing i {

    width: 6px;
    height: 6px;

    border-radius: 50%;

    background: #947fa0;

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


/* ----------------------------------------------------------
   REFUND STATUS
---------------------------------------------------------- */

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

    border-left: 4px solid #dca039;
}

.review strong {

    font-size: 1rem;
    color: #68491b;
}

.review small {

    display: block;

    margin-top: .45rem;

    font-size: .75rem;

    color: #856835;
}

.reply-text {

    white-space: pre-wrap;
}

.decision.approved {

    background: #e9f5ec;

    border-color: #b6d9bd;

    color: #25653d;
}

.decision.rejected {

    background: #fae8e9;

    border-color: #eabfc2;

    color: #a02835;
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


/* ----------------------------------------------------------
   OFFLINE INDICATOR
---------------------------------------------------------- */

.offline-inline {

    display: flex;

    gap: .7rem;

    align-items: center;

    color: #73644e;

    font-size: .81rem;

    line-height: 1.4;
}

.offline-inline strong {

    color: #72521f;
}

.st-key-connection_strip {

    background: #fff6e4 !important;

    border: 1px solid #e9d6b6 !important;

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


/* ----------------------------------------------------------
   ADMIN DASHBOARD
---------------------------------------------------------- */

.admin-title {

    margin: .4rem 0 .8rem;
}

.admin-title h1 {

    font-family: Georgia, serif;

    font-size: clamp(2.25rem, 4vw, 3.8rem);

    font-weight: normal;

    letter-spacing: -.06em;

    margin: .2rem 0 .35rem;
}

.admin-title p {

    color: var(--muted);

    margin: 0;
}

.admin-card h3 {

    font-size: 1.18rem;

    font-weight: 740;

    margin: 0;
}

.admin-card p {

    font-size: .77rem;

    color: var(--muted);

    overflow-wrap: anywhere;

    margin: .25rem 0;
}

.queue-label {

    display: flex;

    align-items: center;

    justify-content: space-between;

    margin: .45rem 0;
}

.queue-label h2 {

    font-size: 1.25rem;

    font-weight: 720;

    margin: 0;
}

.queue-label span {

    font-size: .78rem;

    color: #805f2c;

    background: #f4e6c8;

    border-radius: 99px;

    padding: .28rem .75rem;
}

.queue-empty {

    min-height: 250px;

    display: grid;
    place-content: center;

    text-align: center;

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

    border: 1px solid var(--line) !important;

    border-radius: 20px !important;

    box-shadow: 0 10px 26px -21px #33284677;
}


/* ----------------------------------------------------------
   BUTTONS
---------------------------------------------------------- */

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

    box-shadow: 0 5px 15px #47364c0e;
}

.stButton > button[kind="primary"],
.stFormSubmitButton > button[kind="primary"],
[data-testid="stBaseButton-primaryFormSubmit"] {

    background: var(--indigo) !important;

    color: #fffdf9 !important;

    border-color: var(--indigo) !important;
}

.stButton > button[data-testid="stBaseButton-primary"],
.stFormSubmitButton > button[data-testid="stBaseButton-primaryFormSubmit"],
.stButton > button[data-testid="stBaseButton-primary"]:hover:not(:disabled),
.stFormSubmitButton > button[data-testid="stBaseButton-primaryFormSubmit"]:hover:not(:disabled),
.stButton > button[kind="primary"]:hover:not(:disabled),
.stFormSubmitButton > button[kind="primary"]:hover:not(:disabled) {

    color: #fffdf9 !important;

    background: var(--indigo) !important;

    border-color: var(--indigo) !important;
}

.stButton > button[kind="primary"] p,
.stFormSubmitButton > button[kind="primary"] p,
.stButton > button[data-testid="stBaseButton-primary"] p,
.stFormSubmitButton > button[data-testid="stBaseButton-primaryFormSubmit"] p {

    color: #fffdf9 !important;
}

.stButton > button:disabled,
.stFormSubmitButton > button:disabled {

    opacity: .55;
}


/* ----------------------------------------------------------
   CUSTOMER SWITCHING
---------------------------------------------------------- */

[data-testid="stRadioGroup"] {

    width: 100% !important;

    display: flex !important;

    gap: 4px !important;

    padding: 4px !important;

    background: #e9e1d7 !important;

    border-radius: 11px !important;
}

[data-testid="stRadioGroup"] > div {

    flex: 1 !important;

    min-width: 0 !important;
}

[data-testid="stRadioOption"] {

    display: flex !important;

    justify-content: center !important;

    width: 100% !important;

    padding: .45rem .3rem !important;

    border-radius: 8px !important;

    color: #5b526c !important;
}

[data-testid="stRadioOption"] > div > div:first-child {

    display: none !important;
}

[data-testid="stRadioOption"] p {

    font-weight: 650 !important;
}

[data-testid="stRadioOption"][data-selected="true"] {

    background: var(--indigo) !important;
}

[data-testid="stRadioOption"][data-selected="true"] p {

    color: #fffdf9 !important;
}

.st-key-support_panel [data-testid="stRadioGroup"] {

    background: #15132454 !important;
}

.st-key-support_panel [data-testid="stRadioOption"] p {

    color: #e4dced !important;
}

.st-key-support_panel
[data-testid="stRadioOption"][data-selected="true"] {

    background: #edcc94 !important;

    box-shadow: 0 2px 9px #16121e50 !important;
}

.st-key-support_panel
[data-testid="stRadioOption"][data-selected="true"] p {

    color: #342640 !important;
}

[data-testid="stRadioOption"]:focus-within {

    outline: 3px solid #d9a353 !important;

    outline-offset: 2px !important;
}


/* ----------------------------------------------------------
   CHAT INPUT
---------------------------------------------------------- */

[data-testid="stTextInput"]
[data-baseweb="input"]:focus-within {

    border-color: #b18b45 !important;
}

[data-testid="stTextInput"]
[data-baseweb="base-input"]:focus-within {

    border-color: #b18b45 !important;
}

[data-testid="stChatInput"] {

    background: transparent !important;
}

[data-testid="stChatInput"] textarea {

    color: var(--ink) !important;

    background: transparent !important;
}

[data-testid="stTextInput"] input {

    color: var(--ink) !important;

    background: #fffdf9 !important;
}

[data-testid="stChatInput"] > div {

    border-radius: 16px !important;

    background: #f9f5ee !important;
}

[data-testid="stChatInput"]
[data-baseweb="textarea"] {

    border-radius: 16px !important;

    background: #fffdf9 !important;

    border-color: #cfc4d8 !important;

    box-shadow:
        0 8px 22px -19px #392c5077,
        inset 0 1px 2px #3d30580b !important;
}

[data-testid="stChatInput"] button {

    background: var(--indigo) !important;

    color: #fffaf1 !important;

    border-radius: 11px !important;
}

[data-testid="stChatInput"] button:disabled {

    opacity: .45 !important;
}

[data-testid="stExpander"] {

    border-color: #e2d9ce !important;

    border-radius: 13px !important;

    background: #fffdf9 !important;
}

[data-testid="stExpander"] summary {

    color: var(--ink) !important;
}

.stApp button:focus-visible,
.stApp a:focus-visible,
.stApp textarea:focus-visible,
.stApp input:focus-visible {

    outline: 3px solid #af7d2c !important;

    outline-offset: 3px !important;
}

.stApp [data-testid="stTextInput"] label p {

    color: var(--ink) !important;
}


/* ----------------------------------------------------------
   RESPONSIVE MOBILE DESIGN
---------------------------------------------------------- */

@media (max-width: 760px) {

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

    [data-testid="stHorizontalBlock"]:has(.st-key-support_panel) {

        gap: 1rem !important;
    }

    .st-key-support_panel {

        padding: .85rem !important;

        border-radius: 17px !important;
    }

    .st-key-support_panel .side-heading,
    .st-key-support_panel .guide,
    .st-key-support_panel .side-rule {

        display: none !important;
    }

    .st-key-support_panel
    [data-testid="stElementContainer"]:has(.guide),

    .st-key-support_panel
    [data-testid="stElementContainer"]:has(.side-heading),

    .st-key-support_panel
    [data-testid="stElementContainer"]:has(.side-rule) {

        display: none !important;
    }

    .st-key-demo_card {

        padding: .75rem !important;
    }

    .st-key-chat_surface,
    .st-key-admin_access {

        padding: 1rem !important;

        border-radius: 19px !important;
    }

    .chat-heading .chat-language {

        display: none;
    }

    .welcome {

        margin: 1.25rem auto .8rem;

        padding: .2rem 0 .6rem;
    }

    .welcome h2 {

        font-size: 2.15rem;
    }

    .welcome-tag {

        font-size: 1rem;
    }

    .welcome p {

        font-size: .86rem;
    }

    [class*="st-key-quick_"] button {

        min-height: 54px !important;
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
}

@media (prefers-reduced-motion: reduce) {

    .typing i {

        animation: none;
    }
}

</style>
"""


# ============================================================
# UI HELPER FUNCTIONS
# ============================================================

def display(markup):

    st.html(markup)


def esc(value):

    return html.escape(str(value), quote=True)


def notice(text, title=None):

    heading = (
        f"<strong>{esc(title)}</strong>"
        if title else ""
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

        if role == "customer":

            name = "Customer" if admin else "You"

        else:

            name = "Agent" if admin else f"{STORE_NAME} support"

        avatar = (
            '<span class="msg-avatar" aria-hidden="true">S</span>'
            if role == "agent" else ""
        )

        parts.append(
            f'<div class="message {role}">'
            f'{avatar}'
            '<div class="bubble-wrap">'
            f'<span class="msg-name">{esc(name)}</span>'
            f'<div class="bubble">{esc(text)}</div>'
            '</div></div>'
        )

    parts.append("</div>")

    return "".join(parts)


def review_card(pending):

    display(
        '<section class="review" '
        'aria-label="Refund under review">'
        '<strong>◷ Refund under review</strong>'
        f'<div class="reply-text">{esc(pending["review_reply"])}</div>'
        '<small>Waiting for human approval · '
        'Checking every 5 seconds.</small>'
        '</section>'
    )


def connection_strip(customer):

    with st.container(
        key="connection_strip",
        horizontal=True,
        gap="small",
        vertical_alignment="center",
    ):

        message = (
            "Support is temporarily unavailable."
            if customer
            else "Start your FastAPI server, then retry."
        )

        display(
            '<div class="offline-inline" role="status">'
            '<span><strong>Backend offline.</strong> '
            f'{esc(message)}</span></div>'
        )

        if st.button(
            "Retry connection",
            key="retry_backend"
        ):

            check_health.clear()
            st.rerun()


# ============================================================
# BACKEND HEALTH AND REFUND POLLING
# ============================================================

@st.fragment(run_every="15s")
def health_monitor():

    online = check_health()

    if online != st.session_state.get("online"):

        st.session_state.online = online

        st.rerun()


@st.fragment(run_every="5s")
def poll_refund(customer, thread, agent_count_before):

    pending = pending_for(customer, thread)

    if (
        not pending
        or pending["agent_count_before"] != agent_count_before
    ):

        return

    try:

        saved = get_history(customer, thread)

        old = st.session_state.chat_cache.get(customer, {})

        if count_agents(saved) > agent_count_before:

            st.session_state.chat_cache[customer] = {
                "thread": thread,
                "messages": saved,
                "error": "",
                "ready": True,
            }

            reconcile_pending(customer, thread, saved)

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

            clear_missing(customer, thread)

            st.rerun()

        else:

            notice(
                "No update yet. "
                "Automatic polling will continue."
            )

    except (requests.RequestException, ValueError):

        notice(
            "Connection problem. "
            "Automatic polling will continue."
        )


# ============================================================
# SEND MESSAGE
# ============================================================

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
        "text": text
    }

    st.session_state.chat_notices.pop(customer, None)

    st.rerun()


def perform_send(customer, thread, messages, text):

    try:

        payload = {
            "customer_id": customer,
            "message": text
        }

        if thread:

            payload["thread_id"] = thread

        response = api(
            "POST",
            "/chat",
            payload=payload
        )

        new_thread = response.get("thread_id")

        reply = response.get("reply")

        status = response.get("status")

        if (
            not isinstance(new_thread, str)
            or not new_thread
            or not isinstance(reply, str)
            or status not in ("ok", "awaiting_approval")
        ):

            raise ValueError("Invalid chat response")

        enqueue(
            "set_thread",
            customer=customer,
            thread=new_thread
        )

        optimistic = [
            *messages,
            {
                "role": "customer",
                "text": text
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
                }
            )

        else:

            optimistic.append({
                "role": "agent",
                "text": reply
            })

        st.session_state.chat_cache[customer] = {
            "thread": new_thread,
            "messages": optimistic,
            "error": "",
            "ready": True,
        }

        history_sync(customer, new_thread)

    except APIError as error:

        if error.status == 404 and thread:

            clear_missing(customer, thread)

            st.session_state.chat_notices[customer] = (
                "Previous chat not found. "
                "Send your message in a new conversation."
            )

        else:

            st.session_state.chat_notices[customer] = (
                f"Message not confirmed (HTTP {error.status}). "
                "Check conversation history before retrying."
            )

            if thread:

                st.session_state.chat_cache[customer]["ready"] = False

                st.session_state.chat_cache[customer]["error"] = (
                    "Refresh conversation history."
                )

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

            st.session_state.chat_cache[customer]["ready"] = False

            st.session_state.chat_cache[customer]["error"] = (
                "Refresh conversation history."
            )

    finally:

        st.session_state.queued_send = None

    st.rerun()


# ============================================================
# CUSTOMER PAGE
# ============================================================

def customer_page():

    busy = st.session_state.queued_send is not None

    side, main = st.columns(
        [1.04, 2.65],
        gap="medium"
    )

    # --------------------------------------------------------
    # LEFT SUPPORT PANEL
    # --------------------------------------------------------

    with side:

        with st.container(key="support_panel"):

            display(
                '<div class="side-heading">'
                '<span class="kicker">CUSTOMER CARE</span>'
                '<h1>Support,<br>'
                '<span>made simple.</span></h1>'
                '<p>Orders, delivery, returns and refunds — '
                'in one place.</p>'
                '</div>'
                '<div class="side-rule"></div>'
            )

            with st.container(key="demo_card"):

                display(
                    '<div class="demo-title">Demo customer</div>'
                    '<div class="demo-note">Demo, not real login</div>'
                )

                if "customer_picker" not in st.session_state:

                    st.session_state.customer_picker = (
                        st.session_state.chat_customer
                    )

                customer = st.radio(
                    "Select demo customer",
                    CUSTOMERS,
                    key="customer_picker",
                    horizontal=True,
                    label_visibility="collapsed",
                    disabled=busy,
                )

                st.session_state.chat_customer = customer

                display(
                    '<div class="chat-foot">'
                    'Conversations are kept separate.'
                    '</div>'
                )

            display(
                '<div class="guide">'
                '<div><strong>Languages</strong>'
                'English, Hindi, Hinglish</div></div>'

                '<div class="guide">'
                '<div><strong>Human review</strong>'
                'Some refunds require a human decision.'
                '</div></div>'
            )

    # --------------------------------------------------------
    # CUSTOMER CHAT HISTORY
    # --------------------------------------------------------

    thread = st.session_state.store["threads"].get(customer)

    cache = st.session_state.chat_cache.get(customer)

    if cache is None or cache.get("thread") != thread:

        with st.spinner("Loading conversation…"):

            history_sync(customer, thread)

        if st.session_state.storage_commands:

            st.rerun()

    cache = st.session_state.chat_cache.get(customer, {})

    thread = st.session_state.store["threads"].get(customer)

    history = cache.get("messages", [])

    pending = pending_for(customer, thread)

    queued = st.session_state.queued_send

    sending = bool(
        queued
        and queued["customer"] == customer
    )

    unavailable = (
        not st.session_state.online
        or bool(pending)
        or sending
        or not cache.get("ready", False)
    )

    # --------------------------------------------------------
    # MAIN CHAT SPACE
    # --------------------------------------------------------

    with main:

        with st.container(key="chat_surface"):

            display(
                '<div class="chat-heading">'
                '<span class="avatar" aria-hidden="true">S</span>'
                f'<div><h2>{esc(STORE_NAME)} Support</h2>'
                f'<p>{esc(customer)} · Customer care</p></div>'
                '<span class="chat-language">'
                'Multilingual support'
                '</span></div>'
            )

            if not st.session_state.online:

                connection_strip(customer=True)

            # Welcome section

            if (
                not history
                and not pending
                and not sending
                and cache.get("ready")
            ):

                display(
                    '<div class="welcome">'
                    '<div class="welcome-tag">नमस्ते!</div>'
                    '<h2>How can we help?</h2>'
                    '<p>Ask us anything about your order. '
                    'From delivery to refunds, '
                    'we are here to help.</p>'
                    '</div>'
                )

            # Conversation

            if history or sending:

                visible = list(history)

                if sending:

                    visible.append({
                        "role": "customer",
                        "text": queued["text"]
                    })

                display(messages_markup(visible))

            # Typing indicator

            if sending:

                display(
                    '<div class="typing" role="status">'
                    '<i></i><i></i><i></i>'
                    'Preparing your reply…'
                    '</div>'
                )

            # Refund review

            if pending:

                review_card(pending)

                poll_refund(
                    customer,
                    pending["thread_id"],
                    pending["agent_count_before"],
                )

            # Suggested questions

            elif not sending and cache.get("ready"):

                display(
                    '<div class="quick-label">'
                    'Suggested questions'
                    '</div>'
                )

                for i in range(0, len(QUICK_PROMPTS), 2):

                    columns = st.columns(
                        2,
                        gap="small"
                    )

                    for j, col in enumerate(columns):

                        prompt = QUICK_PROMPTS[i + j]

                        with col:

                            if st.button(
                                QUICK_LABELS[i + j],
                                key=f"quick_{customer}_{i+j}",
                                use_container_width=True,
                                disabled=unavailable,
                            ):

                                schedule_message(
                                    customer,
                                    prompt
                                )

            # History errors

            if cache.get("error") and not pending:

                notice(cache["error"])

                if st.button(
                    "History refresh",
                    key=f"refresh_{customer}",
                    disabled=sending,
                ):

                    history_sync(customer, thread)

                    st.rerun()

            if st.session_state.chat_notices.get(customer):

                notice(
                    st.session_state.chat_notices[customer]
                )

            # Chat input

            if not st.session_state.online:

                placeholder = "Support is offline…"

            elif pending:

                placeholder = (
                    "Waiting for refund confirmation…"
                )

            else:

                placeholder = "Type your message…"

            text = st.chat_input(
                placeholder,
                max_chars=MAX_CHARS,
                key=f"message_{customer}",
                disabled=unavailable,
            )

            display(
                '<div class="chat-foot composer-foot">'
                'Max 4,000 characters · '
                'Never share OTPs or passwords.'
                '</div>'
            )

            if text:

                schedule_message(customer, text)

            if sending:

                perform_send(
                    customer,
                    thread,
                    history,
                    queued["text"]
                )


# ============================================================
# ADMIN DASHBOARD
# ============================================================

def admin_page():

    display(
        '<div class="admin-title">'
        '<h1>Refund review</h1>'
        '<p>Review requests requiring a human decision.</p>'
        '</div>'
    )

    if not st.session_state.online:

        connection_strip(customer=False)

    side, body = st.columns(
        [1, 2.6],
        gap="large"
    )

    # Admin access panel

    with side:

        with st.container(key="admin_access"):

            display(
                '<div class="demo-title">Admin access</div>'
                '<div class="demo-note">'
                'Enter your backend admin key to approve '
                'or reject refunds.'
                '</div>'
            )

            with st.form(
                "admin_key_form",
                border=False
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

                st.session_state["admin_secret"] = key_input

            admin_key = st.session_state.get(
                "admin_secret", ""
            )

            key_status = (
                "Key entered. Validated by backend when you decide. "
                if admin_key else ""
            )

            display(
                '<div class="chat-foot">'
                f'{key_status}'
                'Key stays in session memory only.'
                '</div>'
            )

        display(
            '<div class="guide" style="display:block">'
            '<strong>About this queue</strong>'
            'Only pending threads saved by this browser appear here. '
            'This is not a global refund list.'
            '</div>'
        )

        if st.button(
            "Refresh queue / history",
            use_container_width=True
        ):

            st.rerun()

    # Pending refund queue

    queue = [
        p for p in st.session_state.store["pending"]
        if not p["decision_sent"]
    ]

    results = st.session_state.admin_results

    cards = [
        p for p in queue
        if review_key(p) not in results
    ]

    cards += [
        item["pending"]
        for item in results.values()
    ]

    with body:

        display(
            '<div class="queue-label">'
            '<h2>Review queue</h2>'
            f'<span>{len(queue)} pending</span>'
            '</div>'
        )

        if not cards:

            display(
                '<div class="queue-empty"><div>'
                '<span style="font-size:2.2rem;color:#746386">▤</span>'
                '<h3>No pending refunds</h3>'
                '<p>Threads awaiting human approval will appear here.</p>'
                '</div></div>'
            )

        for i in range(0, len(cards), 2):

            cols = st.columns(
                2,
                gap="medium"
            )

            for j, col in enumerate(cols):

                if i + j >= len(cards):

                    break

                pending = cards[i + j]

                with col:

                    render_refund(
                        pending,
                        admin_key
                    )


# ============================================================
# INDIVIDUAL REFUND CARD
# ============================================================

def render_refund(pending, admin_key):

    key = review_key(pending)

    thread = pending["thread_id"]

    customer = pending["customer_id"]

    baseline = pending["agent_count_before"]

    outcome = st.session_state.admin_results.get(key)

    with st.container(
        border=True,
        key=f"refund_card_{key}"
    ):

        display(
            '<div class="admin-card">'
            f'<h3>{esc(customer)}</h3>'
            f'<p>Thread: {esc(thread)}</p>'
            '</div>'
        )

        loaded = False

        history = []

        if outcome:

            history = outcome.get("history", [])

        else:

            try:

                history = get_history(customer, thread)

                loaded = True

                if count_agents(history) > baseline:

                    st.session_state.admin_results[key] = {
                        "pending": pending,
                        "history": history,
                        "status": "closed",
                        "reply": (
                            "A newer agent reply is already in history. "
                            "Removed from local queue."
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
                            "Conversation not found or not owned "
                            "by customer (404). Removed from local queue."
                        ),
                    }

                    enqueue(
                        "clear_thread",
                        customer=customer,
                        thread=thread
                    )

                    enqueue(
                        "remove_pending",
                        thread=thread,
                        before=baseline,
                    )

                    st.rerun()

                notice(
                    f"Conversation could not be loaded "
                    f"(HTTP {error.status}). Refresh before deciding."
                )

            except (
                requests.RequestException,
                ValueError,
            ):

                notice(
                    "Conversation could not be loaded. "
                    "Refresh before deciding."
                )

        # Conversation preview

        with st.expander(
            "Conversation",
            expanded=True,
        ):

            if history:

                display(
                    messages_markup(
                        history,
                        admin=True
                    )
                )

            elif loaded:

                st.caption("No messages saved in history.")

            if pending["review_reply"]:

                display(
                    '<div class="review">'
                    '<strong>Under-review reply '
                    '(not saved in history)</strong>'
                    '<div class="reply-text">'
                    f'{esc(pending["review_reply"])}'
                    '</div></div>'
                )

        # Completed refund decision

        if outcome:

            status = outcome["status"]

            style = (
                status.lower()
                if status.lower() in ("approved", "rejected")
                else "neutral"
            )

            display(
                f'<div class="decision {style}" role="status">'
                f'<strong>{esc(status)}</strong>'
                f'<div class="reply-text">'
                f'{esc(outcome["reply"])}'
                '</div></div>'
            )

            return

        error = st.session_state.admin_errors.get(key)

        if error:

            notice(error)

        disabled = (
            not admin_key
            or not loaded
            or not st.session_state.online
        )

        confirmation = st.session_state.admin_confirm.get(key)

        # Confirm approval or rejection

        if confirmation is not None:

            label = (
                "approval"
                if confirmation
                else "rejection"
            )

            notice(
                f"Send this decision to the backend for {customer}?",
                f"Confirm {label}?"
            )

            cancel, confirm = st.columns(2)

            if cancel.button(
                "Cancel",
                key=f"cancel_{key}",
                use_container_width=True,
            ):

                st.session_state.admin_confirm.pop(key, None)

                st.rerun()

            if confirm.button(
                f"Confirm {label}",
                key=f"confirm_{key}",
                type="primary",
                use_container_width=True,
                disabled=disabled,
            ):

                with st.spinner("Submitting decision…"):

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

                        status = result.get("refund_status")

                        reply = result.get("reply")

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
                            key, None
                        )

                        st.session_state.admin_errors.pop(
                            key, None
                        )

                    except APIError as exc:

                        if exc.status == 401:

                            st.session_state.admin_errors[key] = (
                                "Incorrect admin key (401). Try again."
                            )

                        elif exc.status == 409:

                            st.session_state.admin_results[key] = {
                                "pending": pending,
                                "history": history,
                                "status": "closed",
                                "reply": (
                                    "Nothing is pending on this thread "
                                    "(409). Local queue updated."
                                ),
                            }

                            enqueue(
                                "decision_sent",
                                thread=thread,
                                before=baseline,
                            )

                            st.session_state.admin_confirm.pop(
                                key, None
                            )

                            st.session_state.admin_errors.pop(
                                key, None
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

        # Approve and reject buttons

        else:

            reject, approve = st.columns(2)

            if reject.button(
                "Reject",
                key=f"reject_{key}",
                use_container_width=True,
                disabled=disabled,
            ):

                st.session_state.admin_confirm[key] = False

                st.rerun()

            if approve.button(
                "Approve",
                key=f"approve_{key}",
                type="primary",
                use_container_width=True,
                disabled=disabled,
            ):

                st.session_state.admin_confirm[key] = True

                st.rerun()


# ============================================================
# APPLICATION ENTRY POINT
# ============================================================

initialize()

customer_route = st.Page(
    customer_page,
    title="Customer chat",
    default=True,
)

admin_route = st.Page(
    admin_page,
    title="Admin",
    url_path="admin",
)

selected = st.navigation(
    [customer_route, admin_route],
    position="hidden",
)


# Apply frontend styling

display(CSS)


# Restore browser session

synchronize_browser()


# Check backend

st.session_state.online = check_health()

online = st.session_state.online

dot_class = "dot" if online else "dot offline"

connection_label = "Online" if online else "Offline"


# Brand header

display(
    '<header class="topbar">'
    '<div class="brand">'
    '<span class="brandmark" aria-hidden="true">S.</span>'
    '<div>'
    f'<div class="brandname">{esc(STORE_NAME)}<b>.</b></div>'
    '<div class="brandsub">Customer support</div>'
    '</div>'
    '</div>'

    '<div class="connection" role="status">'
    f'<span class="{dot_class}"></span>'
    f'{connection_label}'
    '</div>'
    '</header>'
)


# Navigation

with st.container(
    key="nav_row",
    horizontal=True,
    gap="small",
):

    st.page_link(
        customer_route,
        label="Customer chat",
        icon=":material/chat:",
        disabled=bool(st.session_state.queued_send),
    )

    st.page_link(
        admin_route,
        label="Admin",
        icon=":material/shield:",
        disabled=bool(st.session_state.queued_send),
    )


# Automatic connectivity monitoring

health_monitor()


# Wait for session restoration

if not st.session_state.storage_ready:

    st.caption("Loading your session…")

    st.stop()


if not st.session_state.storage_available:

    notice(
        "Browser storage unavailable. Chat IDs and queue "
        "may not survive refresh or other tabs.",
        "Session-only storage"
    )


# Render the selected page

selected.run()