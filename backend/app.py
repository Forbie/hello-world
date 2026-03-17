"""
Flask REST API for Norwegian Real Estate Agent Accuracy tool.

Endpoints:
  GET  /api/agents          — ranked agent statistics
  GET  /api/listings        — recent sold listings
  GET  /api/summary         — market-wide summary stats
  POST /api/scrape          — trigger live scrape (rate-limited)
  POST /api/seed            — populate with demo data
"""
import logging
import threading

from flask import Flask, jsonify, request
from flask_cors import CORS

from models import init_db
from analysis import get_agent_stats, get_market_summary, get_recent_listings

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)

init_db()

_scrape_lock = threading.Lock()
_scrape_status = {'running': False, 'last_result': None}


@app.get('/api/summary')
def summary():
    return jsonify(get_market_summary())


@app.get('/api/agents')
def agents():
    min_listings = request.args.get('min_listings', default=3, type=int)
    return jsonify(get_agent_stats(min_listings=min_listings))


@app.get('/api/listings')
def listings():
    limit = request.args.get('limit', default=50, type=int)
    return jsonify(get_recent_listings(limit=limit))


@app.post('/api/scrape')
def trigger_scrape():
    if _scrape_status['running']:
        return jsonify({'status': 'already_running'}), 409

    pages = request.json.get('pages', 3) if request.is_json else 3

    def run():
        from scraper import scrape_sold_listings
        _scrape_status['running'] = True
        try:
            saved = scrape_sold_listings(pages=pages)
            _scrape_status['last_result'] = {'saved': saved}
        except Exception as e:
            log.error(f'Scrape failed: {e}')
            _scrape_status['last_result'] = {'error': str(e)}
        finally:
            _scrape_status['running'] = False

    if _scrape_lock.acquire(blocking=False):
        try:
            t = threading.Thread(target=run, daemon=True)
            t.start()
        finally:
            _scrape_lock.release()

    return jsonify({'status': 'started', 'pages': pages}), 202


@app.post('/api/seed')
def seed():
    from scraper import seed_demo_data
    saved = seed_demo_data()
    return jsonify({'status': 'ok', 'seeded': saved})


@app.get('/health')
def health():
    return jsonify({'status': 'ok'})


if __name__ == '__main__':
    app.run(debug=True, port=5000)
