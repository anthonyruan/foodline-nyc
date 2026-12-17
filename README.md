# FoodLine NYC

A restaurant owner describes tonight's leftovers in one sentence. The app finds a nearby pantry
where need is high, writes the offer, and tries the next pantry if the first one declines.

## Run it

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/streamlit run app.py
```

Without a Claude API key the app runs as an "Offline demo" with simple rules. To use Claude, copy
`.env.example` to `.env`, add your key there, and restart. Never commit `.env`.

Run the tests with `.venv/bin/pytest`.

## What is real and what is simulated

- Live from NYC Open Data: neighborhood need scores (4kc9-zrs2) and farmers markets (8vwk-6iz2).
  If the API is down, the app uses the saved CSV and says so in the footer.
- Real, saved file: pantries from the U.S. EPA. Use this data only for food recovery.
- Simulated: every pantry reply, capacity, closing time and refrigeration detail.
- The app has no code that can contact a pantry.

## Known limits

- Distance starts at the neighborhood center, not the restaurant's address, and is a straight line.
- Deadlines after midnight are not supported.
- Two EPA records are left out because their address and map location are over 1 mile apart.
- EPA listings may be out of date. Call a pantry before any real delivery.
