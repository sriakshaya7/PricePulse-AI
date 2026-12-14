# PricePulse

PricePulse is a full-stack ML demo for tracking a product across e-commerce platforms, comparing prices, predicting whether the user should buy or wait, and raising alerts when a product hits a target or historical low.

## What It Does

- Add a product name or product URL.
- Verify matching listings across Amazon, Flipkart, Croma, and Reliance Digital demo adapters.
- Store current prices and price history in SQLite.
- Compare the best current platform price with target price and historical low.
- Generate alerts when a tracked product reaches a low point.
- Show an ML-style buy/wait recommendation with a score, predicted price, and drop probability.
- Show the model features and signals behind each recommendation.
- Explain how product listings were matched across platforms.
- Simulate in-app notification delivery from generated alerts.

## Run Locally

This project intentionally uses only Python standard library modules, so it can run without installing packages.

```powershell
python app.py
```

Open:

```text
http://127.0.0.1:8000
```

The app creates `pricepulse.db` automatically and seeds demo product data on the first run.

## Architecture

```text
Browser UI
   |
Python HTTP API
   |
SQLite database
   |
Marketplace adapters + ML recommendation logic + alert engine
```

## Main Files

- `app.py` - backend API, SQLite schema, seeded data, price refresh, alert logic, and ML recommendation logic
- `static/index.html` - frontend shell
- `static/styles.css` - responsive UI styling
- `static/app.js` - frontend API calls, dashboard rendering, and canvas chart
- `pricepulse.db` - generated local database

## ML Used In This Demo

The demo uses a lightweight explainable model implemented in Python:

- Moving average over recent price history
- Trend slope over historical prices
- Historical-low detection
- Drop-probability scoring
- Buy/wait/watch recommendation
- Price-crash alert rule
- Feature evidence shown in the UI: current best price, historical low, average price, discount from average, trend slope, volatility, and near-low status

For a production or final advanced version, replace this block with:

- Random Forest Regressor for 7-day price prediction
- XGBoost or LightGBM classifier for `BUY_NOW`, `WAIT`, `WATCH`
- Isolation Forest for sudden price crash detection
- Time-series models such as Prophet, ARIMA, or LSTM when enough daily history exists

## LLM Usage Design

An LLM is not required for the core price prediction. It should be used around the ML system for:

- Product title/spec extraction from user URL or search text
- Same-product verification across platforms
- Natural-language explanation for `BUY_NOW` or `WAIT`
- Review summary
- Chatbot questions like "Should I buy this laptop today?"

In this demo, product verification uses deterministic text similarity so it works offline. In the final advanced version, add an LLM parser before matching:

```text
Product title -> brand, model, storage, color, variant, category
```

Then compare structured fields across Amazon, Flipkart, Croma, and other platforms.

## API Endpoints

```text
GET  /api/products          Products, listings, history, alerts, recommendations
GET  /api/alerts            Recent price alerts
GET  /api/notifications     Notification delivery log
GET  /api/model-insights    Model summary and dataset metrics
GET  /api/refresh           Simulate a new price check for one product
POST /api/products          Add and verify a watched product
POST /api/test-notification Queue a demo notification
```

## Database Tables

```text
products
product_listings
price_history
watchlist
alerts
notifications
```

Recommended LLM options:

- OpenAI or Gemini API for easy hosted integration
- Llama or Mistral through Ollama for local/offline demos

## Important Note About Real E-Commerce Data

The current project uses demo marketplace adapters. Direct scraping of Amazon or Flipkart can violate terms or trigger blocking. For a final submission, use one of these safer paths:

- Product advertising APIs or affiliate APIs where available
- Manually collected CSV price history for ML training
- A small approved demo scraper with rate limits and clear attribution
- Mock adapters for the college demo, plus documented production adapter interfaces

## Next Improvements

- Add user authentication
- Add email, Telegram, or browser push notifications
- Replace SQLite with PostgreSQL
- Add Celery/Redis scheduled price checks
- Add live marketplace adapter layer
- Add scikit-learn model training notebook
- Add admin dashboard for crawler status
