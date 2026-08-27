import streamlit as st
import json
from triage import triage_ticket
from account_summary import summarize_account, _load_data

st.set_page_config(page_title="Support AI Assistant", layout="wide")

st.title("Support AI Assistant Platform") 

URGENCY_COLORS = {"P1": "🔴", "P2": "🟠", "P3": "🟡", "P4": "🟢"}

tab1, tab2 = st.tabs([" Ticket Triage", " Account Brief"])

# ---------------------------------------------------------------------------
# TAB 1: Ticket Triage
# ---------------------------------------------------------------------------
with tab1:
    st.header("Ticket Triage Assistant")
    st.caption("Pick an incoming ticket and get an instant classification + draft response.")

    input_mode = st.radio("Ticket source", ["Pick from dataset", "Paste your own ticket"], horizontal=True)

    if input_mode == "Pick from dataset":
        tickets = json.load(open("data/tickets.json"))
        ticket_options = {f"{t['ticket_id']} — {t['subject']}": t for t in tickets}
        selected_label = st.selectbox("Select a ticket", list(ticket_options.keys()))
        ticket = ticket_options[selected_label]

        with st.expander("View original ticket"):
            st.write(f"**Subject:** {ticket['subject']}")
            st.write(f"**Body:** {ticket['body']}")
            st.write(f"**Product:** {ticket.get('product', 'N/A')} | **Plan:** {ticket.get('plan_tier', 'N/A')}")
    else:
        subject = st.text_input("Subject")
        body = st.text_area("Body", height=150)
        product = st.text_input("Product (optional)")
        ticket = {"subject": subject, "body": body, "product": product}

    
    ready = bool(ticket.get("subject", "").strip()) and bool(ticket.get("body", "").strip())
    if not ready:
        st.caption("Enter both a subject and a body to enable triage.")

    if st.button("Triage This Ticket", type="primary", disabled=not ready):
        with st.spinner("Analyzing ticket..."):
            try:
                result = triage_ticket(ticket)
            except Exception as e:
                st.error(f"Something went wrong: {e}")
                result = None

        if result:
            col1, col2, col3 = st.columns(3)
            col1.metric("Urgency", f"{URGENCY_COLORS.get(result['urgency'], '')} {result['urgency']}")
            col2.metric("Product Area", result["product_area"])
            col3.metric("Issue Category", result["issue_category"])

            st.write(f"**Why this urgency:** {result['urgency_reasoning']}")
            st.write(f"**Recommended team:** {result['recommended_team']}")

            st.subheader("Knowledge Base Match")
            if result["kb_match_found"]:
                st.success("Known issue — documented fix found")
            else:
                st.info("No documented fix on file — may need manual review")
            st.write(result["kb_match_reasoning"])

            with st.expander("Technical details"):
                st.write(f"**Cited doc:** {result.get('kb_match_doc') or 'N/A'}")
                candidates = result.get("_retrieved_kb_candidates", [])
                if candidates:
                    st.write("**KB sections considered:**")
                    for c in candidates:
                        st.write(f"- {c}")

            st.subheader("Draft First Response")
            st.text_area("Copy and edit as needed:", result["draft_response"], height=200)

# ---------------------------------------------------------------------------
# TAB 2: Account Brief
# ---------------------------------------------------------------------------
with tab2:
    st.header("TAM Account Health Brief")
    st.caption("Pick an account to generate a QBR-ready summary.")

    accounts, _ = _load_data()
    account_options = {f"{a['account_id']} — {a['company']}": a["account_id"] for a in accounts.values()}
    selected_account_label = st.selectbox("Select an account", list(account_options.keys()))
    account_id = account_options[selected_account_label]

    if st.button("Generate Brief", type="primary"):
        with st.spinner("Building account brief..."):
            try:
                result = summarize_account(account_id)
            except Exception as e:
                st.error(f"Something went wrong: {e}")
                result = None

        if result and "error" in result:
            st.error(result["error"])
        elif result:
            st.subheader(f"{result['company']} ({result['account_id']})")
            st.write(result["executive_summary"])

            st.subheader("Open Risks & Flagged Issues")
            risks = result.get("open_risks", [])
            if not risks:
                st.success("No risks flagged for this account.")
            else:
                for risk in risks:
                    with st.container(border=True):
                        st.write(f"**{risk['risk']}**")
                        if risk.get("source") == "ticket" and risk.get("quote"):
                            st.caption(f"From {risk['ticket_id']}: \"{risk['quote']}\"")
                        elif risk.get("source"):
                            st.caption(f"Source: {risk['source'].replace('_', ' ')}")

            st.subheader("Talking Points for the QBR")
            for point in result.get("talking_points", []):
                st.write(f"- {point}")