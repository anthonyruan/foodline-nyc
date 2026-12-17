"""FoodLine NYC: match surplus restaurant food with nearby pantries."""

from datetime import time
from html import escape

import pydeck as pdk
import streamlit as st
from dotenv import load_dotenv

import data
from agent import QUESTIONS, AgentError, OfflineAgent, clock, make_agent, to_donation
from matching import OfferDesk, find_pantries, nearest

load_dotenv(data.DATA_DIR.parent / ".env")
st.set_page_config(page_title="FoodLine NYC", page_icon=":material/restaurant:", layout="wide")

SAMPLES = {
    "Main demo": "We have 40 lbs of packaged vegetable salads in Coney Island. They need refrigeration and must be delivered by 8pm.",
    "Missing detail": "We have 30 lbs of cooked rice in Chinatown. It must be delivered by 7:30pm.",
    "Very large": "We have 900 lbs of canned soup in Flushing. No refrigeration needed. Deliver by 8pm.",
}


@st.cache_data(ttl=3600, show_spinner="Loading NYC Open Data...")
def get_areas():
    return data.load_neighborhoods()


@st.cache_data(ttl=3600, show_spinner="Loading farmers markets...")
def get_markets():
    return data.load_markets()


def show_map(area, places, label):
    """Orange is the neighborhood center. Green points are places; the first one is larger."""
    points = [{"name": p["name"], "lat": p["lat"], "lng": p["lng"],
                "color": [31, 122, 77], "size": 10 if i == 0 else 7} for i, p in enumerate(places)]
    # Drawn last, so a nearby pantry cannot hide it.
    points.append({"name": f"{label}: {area['name']}", "lat": area["lat"], "lng": area["lng"],
                   "color": [217, 95, 14], "size": 6})
    layer = pdk.Layer("ScatterplotLayer", points, get_position="[lng, lat]", get_fill_color="color",
                      get_radius="size", radius_units="'pixels'", stroked=True,
                      get_line_color=[255, 255, 255], line_width_min_pixels=2, pickable=True)
    reach = max([p["miles"] for p in places], default=1)
    view = pdk.ViewState(latitude=area["lat"], longitude=area["lng"],
                         zoom=13 if reach < 1 else 12 if reach < 2 else 11 if reach < 4 else 10)
    st.pydeck_chart(pdk.Deck([layer], initial_view_state=view, map_style=pdk.map_styles.CARTO_LIGHT,
                             tooltip={"text": "{name}"}), height=330)
    st.caption("Orange: center of your neighborhood. Green: places in the list.")


def show_city_map():
    points = [{"name": p["name"], "lat": p["lat"], "lng": p["lng"]} for p in sites]
    layer = pdk.Layer("ScatterplotLayer", points, get_position="[lng, lat]", get_fill_color=[31, 122, 77, 210],
                      get_radius=6, radius_units="'pixels'", stroked=True, get_line_color=[255, 255, 255],
                      line_width_min_pixels=1, pickable=True)
    view = pdk.ViewState(latitude=40.715, longitude=-73.95, zoom=9.1)
    st.pydeck_chart(pdk.Deck([layer], initial_view_state=view, map_style=pdk.map_styles.CARTO_LIGHT,
                             tooltip={"text": "{name}"}), height=430)


def ask_agent(method, *args):
    """Run the agent. If Claude fails, say so and continue with the offline rules."""
    try:
        return getattr(st.session_state.agent, method)(*args)
    except AgentError as error:
        st.session_state.notice = f"{error} Continuing with the offline rules."
        st.session_state.agent = OfflineAgent()
        return getattr(st.session_state.agent, method)(*args)


def start(text, now):
    st.session_state.update(stage="reading", text=text, now=now, answers=[], desk=OfferDesk(),
                            agent=make_agent(), notice="", donation=None, pick=None)
    read_donation()


def read_donation():
    s = st.session_state
    with st.spinner("Reading your donation..."):
        s.donation, s.missing = to_donation(ask_agent("read", s.text, s.answers, areas), areas)
    if s.missing:
        s.stage = "question"
    else:
        next_pantry()


def next_pantry():
    """Find the next pantry and draft an offer. Nothing is sent here."""
    s = st.session_state
    if s.desk.limit_reached:
        s.stage = "stopped"
        return
    area = areas[s.donation.nta]
    s.ranked, s.rejected, s.radius = find_pantries(s.donation, area, sites, s.now, s.desk.used_ids)
    if not s.ranked:
        s.stage = "stopped"
        return
    top = s.ranked[:3]
    with st.spinner("Choosing a pantry and writing the offer..."):
        s.pick = ask_agent("choose", s.donation, area, top, s.desk.offers)
    s.site = next(site for site in top if site["id"] == s.pick.site_id)
    s.stage = "offer"


def use_sample(text):
    st.session_state.donation_text = text
    st.session_state.stage = "new"


def show_places(title, places, describe):
    rows = "".join(
        f'<li><div><strong>{escape(p["name"])}</strong><span>{escape(describe(p))}</span></div>'
        f'<b>{p["miles"]:.1f} mi</b></li>' for p in places)
    st.html(f'<p class="intro">{title}</p><ul class="places">{rows}</ul>')


def show_facts(donation, area):
    facts = {
        "Food": donation.food,
        "Amount": f"{donation.pounds:g} lbs",
        "From": area["name"],
        "Deliver by": clock(donation.deadline),
        "Refrigeration": "Needed" if donation.needs_refrigeration else "Not needed",
    }
    cells = "".join(f"<div><dt>{name}</dt><dd>{escape(value)}</dd></div>" for name, value in facts.items())
    st.html(f'<dl class="facts">{cells}</dl>')


def show_timeline():
    """Every pantry tried so far, plus the one waiting for approval."""
    s = st.session_state
    rows = []
    for offer in s.desk.offers:
        if offer["reply"] == "accept":
            rows.append(("accepted", offer["name"], "Accepted (simulated reply)"))
        else:
            rows.append(("declined", offer["name"], f'Declined: "{offer["reason"]}" (simulated reply)'))
    if s.stage == "offer":
        rows.append(("waiting", s.site["name"], "Waiting for your approval"))
    items = "".join(
        f'<li class="{kind}"><span class="dot">{number}</span><strong>{escape(name)}</strong>'
        f'<span class="reply">{escape(reply)}</span></li>'
        for number, (kind, name, reply) in enumerate(rows, 1)
    )
    if items:
        st.html(f'<ol class="line">{items}</ol>')


areas, need_is_live = get_areas()
sites = data.load_sites(areas)
st.session_state.setdefault("stage", "new")
st.session_state.setdefault("donation_text", SAMPLES["Main demo"])

st.html(data.DATA_DIR.parent / "style.css")
st.html("""<div class="masthead"><h1>FoodLine NYC</h1>
<p>Tell us what food is left tonight. We find a nearby pantry where need is high and write the offer.</p></div>""")
give_tab, find_tab = st.tabs(["I have food to give", "I need food"])

with give_tab:
    left, right = st.columns([5, 6], gap="large")
    with left:
        text = st.text_area("What do you have?", key="donation_text",
                            help="Include the food, pounds, neighborhood, deadline and whether it needs a fridge.", height=110, max_chars=1000)
        with st.container(horizontal=True, vertical_alignment="bottom"):
            now = st.time_input("Current time (demo)", time(17, 0), width=170)
            go = st.button("Find a pantry", type="primary", disabled=not text.strip())
        with st.container(horizontal=True, vertical_alignment="center"):
            st.caption("Try an example:", width="content")
            for name, sample in SAMPLES.items():
                st.button(name, on_click=use_sample, args=(sample,), key=f"sample_{name}")
        if go:
            start(text, now)
        map_spot = st.container()

    s = st.session_state
    with right:
        if s.stage == "new":
            st.html(f'<p class="intro">{len(sites)} places across the city are listed as accepting food donations.</p>')
            show_city_map()
            st.caption("Source: U.S. EPA. Point at a dot to see its name.")
        else:
            st.caption(f"{s.agent.label}. No real pantry is contacted.")
            if s.notice:
                st.warning(s.notice)

        if s.stage == "question":
            with st.form("question", clear_on_submit=True):
                answer = st.text_input(QUESTIONS[s.missing])
                if st.form_submit_button("Continue", type="primary") and answer.strip():
                    s.answers = [a for a in s.answers if a[0] != s.missing] + [(s.missing, answer)]
                    read_donation()
                    st.rerun()

        if s.stage in ("offer", "accepted", "stopped"):
            d, area = s.donation, areas[s.donation.nta]
            show_facts(d, area)
            show_timeline()

        if s.stage == "offer":
            st.markdown(f"**Why this pantry:** {s.pick.reason}")
            step = len(s.desk.used_ids)
            message = st.text_area("Offer (you can edit it)", s.pick.message, height=190, key=f"message_{step}")
            with st.container(horizontal=True):
                if st.button("Approve and send (simulated)", type="primary", disabled=not message.strip()):
                    s.desk.approve(s.site, message)
                    if s.desk.send_offer(s.site, message)["reply"] == "accept":
                        s.stage = "accepted"
                    else:
                        next_pantry()
                    st.rerun()
                if st.button("Skip this pantry"):
                    s.desk.skip(s.site)
                    next_pantry()
                    st.rerun()

        if s.stage == "accepted":
            st.html(f"""<div class="done"><h3>{s.donation.pounds:g} lbs of food has a home tonight</h3>
<p>Deliver to <b>{escape(s.site["name"])}</b>, {escape(s.site["address"])}, by {clock(s.donation.deadline)}.
It is {s.site["miles"]:.1f} miles away.</p></div>""")

        if s.stage == "stopped":
            why = ("We stopped after 5 offers." if s.desk.limit_reached
                   else f"No pantry within {s.radius} miles fits this donation.")
            st.warning(f"{why} Try a smaller amount, a later deadline or another neighborhood.")
            if s.rejected:
                st.markdown("Why pantries were ruled out (simulated details): "
                            + ", ".join(f"{count} {reason}" for reason, count in s.rejected.items()))

        if s.stage == "offer":
            st.markdown("**Best matches right now**")
            st.dataframe(
                [{"Pantry": p["name"], "Miles": round(p["miles"], 1), "Need points": round(p["need_part"], 2),
                  "Distance points": round(p["distance_part"], 2), "Score": round(p["score"], 2)}
                 for p in s.ranked[:3]],
                hide_index=True, width="stretch",
                column_config={"Pantry": st.column_config.TextColumn(width="medium")})
            st.caption("Score = half neighborhood need, half distance. Distance is from the neighborhood center.")

    if s.stage in ("offer", "accepted"):
        # The chosen pantry goes first so the map highlights it.
        others = [p for p in s.ranked[:3] if p["id"] != s.site["id"]] if s.stage == "offer" else []
        with map_spot:
            show_map(areas[s.donation.nta], [s.site, *others], "Your neighborhood")

with find_tab:
    names = {a["name"]: nta for nta, a in sorted(areas.items(), key=lambda item: item[1]["name"])}
    chosen = st.selectbox("Your neighborhood", list(names), index=list(names).index("Coney Island-Sea Gate"))
    home = areas[names[chosen]]
    markets, markets_are_live = get_markets()
    seasonal = st.checkbox("Include seasonal markets (may be closed for the season)")
    pantries = nearest(data.load_all_pantries(), home, 5)
    near_markets = nearest([m for m in markets if m["year_round"] or seasonal], home, 3)
    st.warning("Call before you go. Hours and availability can change.")
    map_column, list_column = st.columns([5, 6], gap="large")
    with map_column:
        show_map(home, pantries + near_markets, "Your neighborhood")
    with list_column:
        show_places("Nearest pantries and soup kitchens", pantries, lambda p: p["address"])
        show_places("Nearest farmers markets that take EBT", near_markets,
                    lambda m: f"{m['address']}. {m['days']}, {m['hours']}")

st.divider()
sources = [("need scores", need_is_live), ("farmers markets", markets_are_live)]
st.caption(
    "Sources: U.S. EPA (pantries), NYC Open Data ("
    + ", ".join(f"{name}: {'live' if live else 'saved copy, live API unavailable'}" for name, live in sources)
    + "). Pantry replies, capacity, hours and refrigeration are simulated."
)
