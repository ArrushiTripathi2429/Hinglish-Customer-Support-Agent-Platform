"""
Hinglish Customer Support Agent Platform
Single-file Streamlit Frontend

Install:
    python -m pip install --upgrade streamlit requests

Run:
    python -m streamlit run app.py
"""

import copy
import html
import os
import uuid
from urllib.parse import quote

import requests
import streamlit as st


# ============================================================
# 1. PAGE CONFIGURATION
# ============================================================

st.set_page_config(
    page_title="Saath | Customer care",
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

QUICK_PROMPTS = (
    "Mera order ORD-5005 kahan hai?",
    "Return kitne din me kar sakte hain?",
    "ORD-5001 damaged aaya hai, refund chahiye",
    "Mujhe insaan se baat karni hai",
)


# ============================================================
# 2. BROWSER LOCAL STORAGE
# ============================================================

BROWSER_JS = r"""
export default function(component) {

    const { data, parentElement, setStateValue } = component;

    const node = parentElement.querySelector(
        "#saath-storage-bridge"
    );

    const key = "saath-support:streamlit:v1";

    let available = true;

    function read() {
        try {

            const saved = JSON.parse(
                window.localStorage.getItem(key) || "{}"
            );

            return {
                threads:
                    saved.threads &&
                    typeof saved.threads === "object"
                    ? saved.threads : {},

                pending:
                    Array.isArray(saved.pending)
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
                p =>
                    p.thread_id === cmd.thread &&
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
        "Please upgrade Streamlit: "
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


def empty_store():
    return {
        "threads": {},
        "pending": [],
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
        **kwargs,
    }

    apply_command(
        st.session_state.store,
        command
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
        None
    )


def review_key(pending):

    return (
        f'{pending["thread_id"]}:'
        f'{pending["agent_count_before"]}'
    )


# ============================================================
# 3. FASTAPI BACKEND INTEGRATION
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
            before=pending["agent_count_before"],
        )

        st.session_state.chat_notices[customer] = (
            "Review complete. Naya jawab neeche hai."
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
        "Purani chat nahi mili. Nayi chat shuru karein."
    )


def history_sync(customer, thread):

    cache = st.session_state.chat_cache.get(customer, {})

    if not thread:

        st.session_state.chat_cache[customer] = {
            "thread": None,
            "messages": [],
            "error": "",
            "ready": True,
        }

        return

    try:

        messages = get_history(customer, thread)

        st.session_state.chat_cache[customer] = {
            "thread": thread,
            "messages": messages,
            "error": "",
            "ready": True,
        }

        reconcile_pending(
            customer,
            thread,
            messages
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
                f"Chat history load nahi hui "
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
                "Chat history load nahi hui. "
                "Connection check karein."
            ),
            "ready": False,
        }


# ============================================================
# 4. FRONTEND DESIGN AND CUSTOM CSS
# ============================================================

CSS = """
<style>

:root {
    --ink: #25233d;
    --indigo: #2e2852;
    --paper: #fffdf9;
    --cream: #faf7f1;
    --muted: #746d80;
    --line: #e4dcd0;
    --gold: #dca039;
}

.stApp,
[data-testid="stAppViewContainer"] {
    background:
        radial-gradient(
            ellipse at 5% 15%,
            #f4e8d2 0%,
            transparent 41%
        ),
        #faf7f1 !important;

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
        system-ui,
        sans-serif !important;
}

[data-testid="stMainBlockContainer"],
.block-container {
    max-width: 1440px !important;
    padding: 1.3rem 2.6rem 3rem !important;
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
    gap: .8rem;
}

.st-key-saath_browser_storage {
    height: 0 !important;
    min-height: 0 !important;
    overflow: hidden;
}

.stApp h1,
.stApp h2,
.stApp h3,
.stApp p {
    color: var(--ink);
}


/* BRAND HEADER */

.topbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
    padding: .4rem .05rem 1rem;
    border-bottom: 1px solid var(--line);
}

.brand {
    display: flex;
    align-items: center;
    gap: 12px;
}

.brandmark {
    width: 47px;
    height: 47px;
    border-radius: 14px;
    background: var(--indigo);
    color: #ffebc5;
    display: grid;
    place-items: center;
    font-size: 25px;
    font-weight: 700;
}

.brandname {
    font-size: 29px;
    line-height: 1;
    font-weight: 800;
    letter-spacing: -.05em;
}

.brandname b {
    color: #a56e1b;
}

.brandsub {
    font-size: 12px;
    color: var(--muted);
    margin-top: 4px;
}

.connection {
    display: flex;
    align-items: center;
    gap: 8px;
    color: #51466b;
    font-size: 13px;
    font-weight: 700;
    white-space: nowrap;
}

.dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: #b88c33;
    box-shadow: 0 0 0 4px #f6e8ca;
}

.dot.offline {
    background: #918999;
    box-shadow: none;
}


/* SIDEBAR AND CUSTOMER SELECTOR */

.side-heading {
    padding: 1.8rem .1rem .35rem;
}

.kicker {
    color: #826437;
    letter-spacing: .11em;
    font-size: 11px;
    font-weight: 750;
}

.side-heading h1 {
    font-size: clamp(1.9rem, 3vw, 3.12rem);
    line-height: 1.09;
    letter-spacing: -.055em;
    margin: .65rem 0;
    font-weight: 800;
}

.side-heading h1 span {
    color: #88705a;
}

.side-heading p,
.subtle {
    font-size: .93rem;
    color: var(--muted) !important;
    line-height: 1.55;
    margin: 0;
}

.demo-title {
    font-size: .94rem;
    font-weight: 750;
    margin: 0;
    color: var(--ink);
}

.demo-note {
    font-size: .78rem;
    color: var(--muted);
    margin: .15rem 0 .55rem;
}

.guide {
    padding: 1rem .15rem;
    border-top: 1px solid var(--line);
    font-size: .84rem;
    color: var(--muted);
}

.guide strong {
    display: block;
    color: #4e425f;
    font-size: .9rem;
    margin-bottom: .2rem;
}


/* MAIN CHAT PANEL */

.st-key-chat_surface,
.st-key-demo_card,
.st-key-admin_access {
    background: var(--paper) !important;
    border: 1px solid var(--line) !important;
    border-radius: 20px !important;
    box-shadow: 0 14px 40px -28px #30294055 !important;
    padding: 1.1rem !important;
}

.chat-heading {
    display: flex;
    align-items: center;
    gap: 12px;
    border-bottom: 1px solid #ede7dc;
    padding: .15rem .1rem .95rem;
    margin-bottom: .3rem;
}

.avatar {
    background: var(--indigo);
    color: #ffefcf;
    display: grid;
    place-items: center;
    width: 45px;
    height: 45px;
    flex: 0 0 45px;
    border-radius: 13px;
    font-size: 22px;
}

.chat-heading h2 {
    font-size: 1.24rem;
    font-weight: 760;
    line-height: 1.15;
    margin: 0;
}

.chat-heading p {
    font-size: .79rem;
    color: var(--muted);
    margin: 3px 0 0;
}


/* WELCOME SCREEN */

.welcome {
    max-width: 560px;
    margin: 1.65rem auto 1rem;
    text-align: center;
}

.welcome-icon {
    width: 68px;
    height: 68px;
    background: #f2e8d7;
    border: 1px solid #e5d8c1;
    border-radius: 22px;
    color: #5e4d75;
    display: grid;
    place-items: center;
    margin: 0 auto .8rem;
    font-size: 30px;
    transform: rotate(-4deg);
}

.welcome-tag {
    font-weight: 760;
    color: #a16820;
    font-size: 1rem;
}

.welcome h2 {
    font-size: clamp(1.5rem, 2.6vw, 2.4rem);
    line-height: 1.15;
    letter-spacing: -.045em;
    margin: .35rem 0 .5rem;
}

.welcome p {
    font-size: .93rem;
    color: var(--muted);
    line-height: 1.55;
    margin: .1rem;
}

.quick-label {
    font-size: .82rem;
    font-weight: 700;
    color: #685c76;
    margin: .5rem 0 .1rem;
}


/* MESSAGE BUBBLES */

.transcript {
    display: flex;
    flex-direction: column;
    gap: 1rem;
    padding: .3rem .15rem .7rem;
}

.message {
    display: flex;
    align-items: flex-end;
    gap: 8px;
    max-width: 100%;
}

.message.customer {
    justify-content: flex-end;
}

.message.agent {
    justify-content: flex-start;
}

.msg-avatar {
    width: 31px;
    height: 31px;
    flex: 0 0 31px;
    display: grid;
    place-items: center;
    background: var(--indigo);
    color: #ffedcb;
    border-radius: 9px;
    font-size: 14px;
}

.bubble-wrap {
    max-width: min(86%, 680px);
    min-width: 0;
}

.msg-name {
    display: block;
    font-size: .72rem;
    color: #796d85;
    margin: 0 0 4px;
}

.customer .msg-name {
    text-align: right;
}

.bubble {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    background: #f3efe8;
    border: 1px solid #e8e0d4;
    color: var(--ink);
    border-radius: 14px 14px 14px 4px;
    padding: .75rem .93rem;
    font-size: .95rem;
    line-height: 1.55;
}

.customer .bubble {
    background: var(--indigo);
    color: #fffdf9;
    border-color: var(--indigo);
    border-radius: 14px 14px 4px 14px;
}

.blocked {
    font-size: .76rem;
    color: #837a8d;
    text-align: center;
    padding: .25rem;
}


/* TYPING ANIMATION */

.typing {
    display: flex;
    align-items: center;
    gap: 7px;
    color: #6b5d7c;
    font-size: .86rem;
    background: #f4efe7;
    border: 1px solid #e5dbce;
    padding: .7rem;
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


/* REFUND REVIEW AND STATUS NOTICES */

.notice,
.review,
.decision {
    padding: .82rem 1rem;
    border-radius: 13px;
    border: 1px solid #e8d4a7;
    background: #fff4dc;
    color: #705426;
    font-size: .9rem;
    line-height: 1.5;
    overflow-wrap: anywhere;
}

.notice strong,
.review strong,
.decision strong {
    display: block;
    margin-bottom: .22rem;
}

.review {
    border-left: 4px solid #dca039;
    background: #fff2d6;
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
    font-size: .74rem;
    color: #7c7288;
    line-height: 1.4;
}


/* ADMIN DASHBOARD */

.admin-title h1 {
    font-size: clamp(2.1rem, 4vw, 3.3rem);
    font-weight: 800;
    letter-spacing: -.055em;
    margin: .45rem 0 .12rem;
}

.admin-title p {
    color: var(--muted);
    margin: 0 0 .6rem;
}

.admin-card h3 {
    font-size: 1.17rem;
    font-weight: 750;
    margin: 0;
}

.admin-card p {
    font-size: .78rem;
    color: var(--muted);
    overflow-wrap: anywhere;
    margin: .25rem 0;
}

.queue-label {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin: .5rem 0;
}

.queue-label h2 {
    font-size: 1.3rem;
    font-weight: 750;
    margin: 0;
}

.queue-label span {
    font-size: .8rem;
    color: #805f2c;
    background: #f6ead1;
    border-radius: 99px;
    padding: .25rem .7rem;
}

.queue-empty {
    min-height: 250px;
    display: grid;
    place-content: center;
    text-align: center;
    border: 1px dashed #d5cab8;
    border-radius: 17px;
    padding: 2rem;
    background: #fffdf9a9;
}

.queue-empty h3 {
    font-size: 1.5rem;
    margin: .35rem 0;
}

.queue-empty p {
    color: var(--muted);
    font-size: .9rem;
}


/* BUTTONS AND INTERACTION */

.stButton > button,
.stFormSubmitButton > button,
[data-testid="stPageLink"] a {
    border-radius: 11px !important;
    border: 1px solid #ded5e1 !important;
    background: #fffdf9 !important;
    color: #4f426d !important;
    min-height: 44px !important;
    font-weight: 600 !important;
    white-space: normal !important;
    transition: .15s;
}

.stButton > button:hover:not(:disabled),
.stFormSubmitButton > button:hover:not(:disabled),
[data-testid="stPageLink"] a:hover {
    border-color: #b69b71 !important;
    background: #fff4df !important;
    color: var(--indigo) !important;
}

.stButton > button[kind="primary"],
.stFormSubmitButton > button[kind="primary"],
[data-testid="stBaseButton-primaryFormSubmit"] {
    background: var(--indigo) !important;
    color: #fffdf9 !important;
    border-color: var(--indigo) !important;
}

.stButton > button:disabled,
.stFormSubmitButton > button:disabled {
    opacity: .48;
}

[data-testid="stRadioGroup"] {
    width: 100% !important;
    display: flex !important;
    gap: 4px !important;
    padding: 4px !important;
    background: #f0ebe4 !important;
    border-radius: 10px !important;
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
    border-radius: 7px !important;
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

[data-testid="stRadioOption"]:focus-within {
    outline: 3px solid #af7d2c !important;
    outline-offset: 2px !important;
}

[data-testid="stTextInput"] [data-baseweb="input"]:focus-within,
[data-testid="stTextInput"] [data-baseweb="base-input"]:focus-within {
    border-color: #b18b45 !important;
}

.st-key-nav_row {
    gap: .55rem !important;
}

[class*="st-key-refund_card_"] {
    background: var(--paper) !important;
    border-radius: 16px !important;
}


/* CHAT INPUT */

[data-testid="stChatInput"] {
    background: transparent !important;
}

[data-testid="stChatInput"] textarea,
[data-testid="stTextInput"] input {
    color: var(--ink) !important;
    background: white !important;
}

[data-testid="stChatInput"] [data-baseweb="textarea"] {
    border-radius: 15px !important;
    background: #fff !important;
}

[data-testid="stChatInput"] button {
    background: var(--indigo) !important;
    color: white !important;
    border-radius: 10px !important;
}

[data-testid="stExpander"] {
    border-color: #e2d9ce !important;
    border-radius: 12px !important;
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


/* MOBILE RESPONSIVE LAYOUT */

@media (max-width: 700px) {

    [data-testid="stMainBlockContainer"],
    .block-container {
        padding: .8rem .8rem 2rem !important;
    }

    .side-heading {
        padding: .15rem .1rem 0;
    }

    .side-heading h1 {
        font-size: 1.8rem;
    }

    .side-heading p {
        font-size: .86rem;
    }

    .guide,
    .side-heading,
    .stElementContainer:has(.guide),
    .stElementContainer:has(.side-heading),
    [data-testid="stElementContainer"]:has(.guide),
    [data-testid="stElementContainer"]:has(.side-heading) {
        display: none !important;
    }

    .welcome {
        margin: 1rem auto .6rem;
    }

    .welcome-icon {
        width: 58px;
        height: 58px;
        font-size: 24px;
    }

    .st-key-chat_surface,
    .st-key-demo_card,
    .st-key-admin_access {
        padding: .75rem !important;
        border-radius: 15px !important;
    }

    .bubble-wrap {
        max-width: 90%;
    }

    .topbar {
        padding: .25rem 0 .6rem;
    }

    .brandmark {
        width: 39px;
        height: 39px;
        border-radius: 11px;
        font-size: 20px;
    }

    .brandname {
        font-size: 25px;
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
# 5. REUSABLE UI COMPONENTS
# ============================================================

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
            ("Customer" if admin else "Aap")
            if role == "customer"
            else ("Agent" if admin else f"{STORE_NAME} support")
        )

        avatar = (
            '<span class="msg-avatar" aria-hidden="true">'
            'S</span>'
            if role == "agent"
            else ""
        )

        parts.append(
            f'<div class="message {role}">'
            f'{avatar}'
            f'<div class="bubble-wrap">'
            f'<span class="msg-name">{esc(name)}</span>'
            f'<div class="bubble">{esc(text)}</div>'
            f'</div></div>'
        )

    parts.append("</div>")

    return "".join(parts)


def review_card(pending):

    reply = pending["review_reply"]

    display(
        '<section class="review" aria-label="Refund under review">'
        '<strong>◷ Refund under review</strong>'
        f'<div class="reply-text">{esc(reply)}</div>'
        '<small>Human approval ka wait hai · '
        'History har 5 second mein check hogi.</small>'
        '</section>'
    )


# ============================================================
# 6. AUTOMATIC HEALTH CHECK AND REFUND POLLING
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

            reconcile_pending(
                customer,
                thread,
                saved
            )

            st.rerun()

        elif saved != old.get("messages") or old.get("error"):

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
                "Update abhi nahi mila. "
                "Automatic polling jaari hai."
            )

    except (requests.RequestException, ValueError):

        notice(
            "Connection problem. "
            "Automatic polling jaari hai."
        )


# ============================================================
# 7. MESSAGE HANDLING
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
        "text": text,
    }

    st.session_state.chat_notices.pop(
        customer,
        None
    )

    st.rerun()


def perform_send(customer, thread, messages, text):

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
            or status not in ("ok", "awaiting_approval")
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
            },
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

        history_sync(customer, new_thread)

    except APIError as error:

        if error.status == 404 and thread:

            clear_missing(customer, thread)

            st.session_state.chat_notices[customer] = (
                "Purani chat nahi mili. "
                "Nayi chat mein message dobara bhejein."
            )

        else:

            st.session_state.chat_notices[customer] = (
                f"Message confirm nahi hua (HTTP {error.status}). "
                "History check karein before retry."
            )

            if thread:

                st.session_state.chat_cache[customer]["ready"] = False

                st.session_state.chat_cache[customer]["error"] = (
                    "History refresh karein."
                )

    except (
        requests.RequestException,
        ValueError,
        AttributeError,
    ):

        st.session_state.chat_notices[customer] = (
            "Message bhejne ki tasdeeq nahi hui. "
            "Connection aur history check karein before retry."
        )

        if thread:

            st.session_state.chat_cache[customer]["ready"] = False

            st.session_state.chat_cache[customer]["error"] = (
                "History refresh karein."
            )

    finally:

        st.session_state.queued_send = None

    st.rerun()


# ============================================================
# 8. CUSTOMER CHAT SCREEN
# ============================================================

def customer_page():

    busy = st.session_state.queued_send is not None

    side, main = st.columns(
        [1.02, 2.75],
        gap="large",
    )

    # LEFT SECTION

    with side:

        display(
            '<div class="side-heading">'
            '<span class="kicker">HELP CENTRE</span>'
            '<h1>Madad ke liye,<br>'
            '<span>hum saath hain.</span></h1>'
            '<p>Order ho, return ho ya refund — '
            'bas apni baat bataiye. Apni language mein.</p>'
            '</div>'
        )

        with st.container(key="demo_card"):

            display(
                '<div class="demo-title">Demo customer</div>'
                '<div class="demo-note">'
                'Demo, not real login</div>'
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
                'Each customer ki chat alag rakhi jaati hai.'
                '</div>'
            )

        display(
            '<div class="guide">'
            '<strong>Language</strong>'
            'Hinglish, English, हिंदी'
            '</div>'

            '<div class="guide">'
            '<strong>Human review</strong>'
            'Kuch refunds mein human approval lag sakta hai.'
            '</div>'
        )

    # LOAD CUSTOMER HISTORY

    thread = st.session_state.store["threads"].get(customer)

    cache = st.session_state.chat_cache.get(customer)

    if cache is None or cache.get("thread") != thread:

        with st.spinner("Chat history load ho rahi hai…"):

            history_sync(customer, thread)

        if st.session_state.storage_commands:

            st.rerun()

    cache = st.session_state.chat_cache.get(customer, {})

    thread = st.session_state.store["threads"].get(customer)

    history = cache.get("messages", [])

    pending = pending_for(customer, thread)

    queued = st.session_state.queued_send

    sending = bool(
        queued and queued["customer"] == customer
    )

    unavailable = (
        not st.session_state.online
        or bool(pending)
        or sending
        or not cache.get("ready", False)
    )

    # MAIN CHAT INTERFACE

    with main:

        with st.container(key="chat_surface"):

            display(
                '<div class="chat-heading">'
                '<span class="avatar" aria-hidden="true">S</span>'
                f'<div><h2>{esc(STORE_NAME)} Support</h2>'
                f'<p>{esc(customer)} · Customer care</p>'
                '</div></div>'
            )

            # EMPTY CHAT WELCOME

            if (
                not history
                and not pending
                and not sending
                and cache.get("ready")
            ):

                display(
                    '<div class="welcome">'
                    '<span class="welcome-icon" aria-hidden="true">'
                    '♡</span>'
                    '<div class="welcome-tag">नमस्ते!</div>'
                    '<h2>Kaise madad kar sakte hain?</h2>'
                    '<p>Apna sawaal poochhiye — '
                    'order, delivery, return ya refund. '
                    'Jo language aapko comfortable lage.</p>'
                    '</div>'
                )

            # CONVERSATION HISTORY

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

            # TYPING INDICATOR

            if sending:

                display(
                    '<div class="typing" role="status">'
                    '<i></i><i></i><i></i>'
                    'Jawab taiyaar ho raha hai…'
                    '</div>'
                )

            # PENDING REFUND

            if pending:

                review_card(pending)

                poll_refund(
                    customer,
                    pending["thread_id"],
                    pending["agent_count_before"],
                )

            # QUICK ACTIONS

            elif not sending and cache.get("ready"):

                display(
                    '<div class="quick-label">'
                    'Aap kya jaanna chahte hain?'
                    '</div>'
                )

                for i in range(0, len(QUICK_PROMPTS), 2):

                    columns = st.columns(
                        2,
                        gap="small",
                    )

                    for j, col in enumerate(columns):

                        prompt = QUICK_PROMPTS[i + j]

                        with col:

                            if st.button(
                                prompt,
                                key=f"quick_{customer}_{i+j}",
                                use_container_width=True,
                                disabled=unavailable,
                            ):

                                schedule_message(
                                    customer,
                                    prompt,
                                )

            # ERROR AND RETRY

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

            # CHAT COMPOSER

            placeholder = (
                "Apna sawaal yahan likhein…"
                if not pending
                else "Refund review complete hone ka wait hai…"
            )

            text = st.chat_input(
                placeholder,
                max_chars=MAX_CHARS,
                key=f"message_{customer}",
                disabled=unavailable,
            )

            display(
                '<div class="chat-foot">'
                'Hinglish, English या हिंदी · '
                'Max 4,000 characters · '
                'OTP ya passwords share na karein.'
                '</div>'
            )

            if text:

                schedule_message(customer, text)

            if sending:

                perform_send(
                    customer,
                    thread,
                    history,
                    queued["text"],
                )


# ============================================================
# 9. ADMIN DASHBOARD
# ============================================================

def admin_page():

    display(
        '<div class="admin-title">'
        '<h1>Refund review</h1>'
        '<p>Review requests requiring a human decision.</p>'
        '</div>'
    )

    side, body = st.columns(
        [1, 2.6],
        gap="large",
    )

    # ADMIN ACCESS

    with side:

        with st.container(key="admin_access"):

            display(
                '<div class="demo-title">Admin access</div>'
                '<div class="demo-note">'
                'Enter your backend admin key to approve '
                'or reject refunds.</div>'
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

                st.session_state["admin_secret"] = key_input

            admin_key = st.session_state.get(
                "admin_secret",
                ""
            )

            display(
                '<div class="chat-foot">'
                + (
                    "Key entered. Validated by backend "
                    "when you decide. "
                    if admin_key
                    else ""
                )
                + 'Key stays in session memory only.</div>'
            )

        display(
            '<div class="guide">'
            '<strong>About this queue</strong>'
            'Only pending threads saved by this browser '
            'appear here. This is not a global refund list.'
            '</div>'
        )

        if st.button(
            "Refresh queue / history",
            use_container_width=True,
        ):

            st.rerun()

    # BROWSER-LOCAL PENDING QUEUE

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
                '<div class="queue-empty">'
                '<div>'
                '<span style="font-size:2.2rem;color:#746386">'
                '▤</span>'
                '<h3>No pending refunds</h3>'
                '<p>Threads awaiting human approval '
                'will appear here.</p>'
                '</div></div>'
            )

        for i in range(0, len(cards), 2):

            columns = st.columns(
                2,
                gap="medium",
            )

            for j, col in enumerate(columns):

                if i + j >= len(cards):

                    break

                pending = cards[i + j]

                with col:

                    render_refund(
                        pending,
                        admin_key,
                    )


# ============================================================
# 10. REFUND REVIEW CARD AND DECISION HANDLING
# ============================================================

def render_refund(pending, admin_key):

    key = review_key(pending)

    thread = pending["thread_id"]

    customer = pending["customer_id"]

    baseline = pending["agent_count_before"]

    outcome = st.session_state.admin_results.get(key)

    with st.container(
        border=True,
        key=f"refund_card_{key}",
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
                            "Conversation not found or not owned "
                            "by customer (404). Removed from queue."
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

        # DISPLAY CUSTOMER CONVERSATION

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

                st.caption(
                    "No messages saved in history."
                )

            if pending["review_reply"]:

                display(
                    '<div class="review">'
                    '<strong>Under-review reply '
                    '(not saved in history)</strong>'
                    f'<div class="reply-text">'
                    f'{esc(pending["review_reply"])}'
                    '</div></div>'
                )

        # COMPLETED DECISION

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

        # ERROR STATE

        error = st.session_state.admin_errors.get(key)

        if error:

            notice(error)

        disabled = (
            not admin_key
            or not loaded
            or not st.session_state.online
        )

        confirmation = st.session_state.admin_confirm.get(key)

        # CONFIRM DECISION

        if confirmation is not None:

            label = (
                "approval"
                if confirmation
                else "rejection"
            )

            notice(
                f"Send this decision to the backend for {customer}?",
                f"Confirm {label}?",
            )

            cancel, confirm = st.columns(2)

            if cancel.button(
                "Cancel",
                key=f"cancel_{key}",
                use_container_width=True,
            ):

                st.session_state.admin_confirm.pop(
                    key,
                    None
                )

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

                        # The customer still polls until an
                        # actual new agent reply is saved.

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
                                    "thread (409). Local queue updated."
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

        # APPROVE / REJECT BUTTONS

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
# 11. APPLICATION ENTRY POINT AND NAVIGATION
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

# Apply custom design

display(CSS)

# Synchronize browser-local state

synchronize_browser()

# Check backend

st.session_state.online = check_health()

online = st.session_state.online

status_class = " offline" if not online else ""

status_label = "Online" if online else "Offline"


# ============================================================
# 12. GLOBAL HEADER
# ============================================================

display(
    '<header class="topbar">'

    '<div class="brand">'

    '<span class="brandmark" aria-hidden="true">S.</span>'

    '<div>'

    f'<div class="brandname">{esc(STORE_NAME)}<b>.</b></div>'

    '<div class="brandsub">Customer care</div>'

    '</div></div>'

    '<div class="connection" role="status">'

    f'<span class="dot{status_class}"></span>'

    f'{status_label}'

    '</div></header>'
)


# NAVIGATION MENU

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


# OFFLINE FEEDBACK

if not online:

    notice(
        (
            "Start your existing FastAPI server "
            "on port 8000, then retry."
            if selected == admin_route
            else "Support abhi offline hai. "
                 "Backend server check karein."
        ),
        "Backend offline",
    )

    if st.button("Retry connection"):

        check_health.clear()

        st.rerun()


# AUTOMATIC BACKEND STATUS CHECK

health_monitor()


# WAIT FOR BROWSER STORAGE

if not st.session_state.storage_ready:

    st.caption("Browser session load ho rahi hai…")

    st.stop()


if not st.session_state.storage_available:

    notice(
        "Browser storage unavailable. "
        "Chat IDs and queue may not survive "
        "refresh or other tabs.",
        "Session-only storage",
    )


# RENDER SELECTED SCREEN

selected.run()