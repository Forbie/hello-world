"""
Finn.no sold-property scraper.

Scrapes the /eiendom/solgt/ section of Finn.no and stores results in SQLite.
Rate limited to ~1 req/sec to be polite. This is for educational/research use;
for production, use the Infotorg Eiendomsverdi API (commercial agreement required).
"""
import re
import time
import logging
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from sqlalchemy.exc import IntegrityError

from models import Session, Listing, init_db

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger(__name__)

HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (compatible; NorwegianRealEstateResearch/1.0; '
        'educational use)'
    ),
    'Accept-Language': 'nb-NO,nb;q=0.9',
}
BASE_URL = 'https://www.finn.no'
SOLD_URL = f'{BASE_URL}/realestate/sold/search.html'
REQUEST_DELAY = 1.2  # seconds between requests


def _get(url: str, params: dict = None, retries: int = 3) -> requests.Response | None:
    for attempt in range(retries):
        try:
            resp = requests.get(url, params=params, headers=HEADERS, timeout=15)
            resp.raise_for_status()
            return resp
        except requests.RequestException as e:
            wait = 2 ** attempt
            log.warning(f'Request failed ({e}), retrying in {wait}s...')
            time.sleep(wait)
    log.error(f'Failed to fetch {url} after {retries} attempts')
    return None


def _parse_price(text: str) -> float | None:
    """Extract numeric price from a string like '4 500 000 kr'."""
    if not text:
        return None
    digits = re.sub(r'[^\d]', '', text)
    return float(digits) if digits else None


def _parse_listing_page(finn_id: str, url: str) -> dict | None:
    """Fetch an individual sold listing page and extract key fields."""
    resp = _get(url)
    if not resp:
        return None
    soup = BeautifulSoup(resp.text, 'lxml')

    data = {'finn_id': finn_id}

    # Address
    address_tag = soup.find('span', {'data-testid': 'object-address'}) or \
                  soup.find('h1', class_=re.compile(r'address|heading', re.I))
    data['address'] = address_tag.get_text(strip=True) if address_tag else None

    # Municipality (from breadcrumb or meta)
    breadcrumb = soup.find('nav', {'aria-label': re.compile(r'breadcrumb', re.I)})
    if breadcrumb:
        crumbs = [a.get_text(strip=True) for a in breadcrumb.find_all('a')]
        data['municipality'] = crumbs[-1] if crumbs else None
    else:
        data['municipality'] = None

    # Asking price (prisantydning)
    asking_tag = soup.find(string=re.compile(r'prisantydning', re.I))
    if asking_tag:
        parent = asking_tag.find_parent()
        price_sibling = parent.find_next_sibling() if parent else None
        data['asking_price'] = _parse_price(
            price_sibling.get_text(strip=True) if price_sibling else None
        )
    else:
        data['asking_price'] = None

    # Sold price — look for "Solgt for" or final price indicator
    sold_tag = soup.find(string=re.compile(r'solgt\s+for|salgspris', re.I))
    if sold_tag:
        parent = sold_tag.find_parent()
        price_sibling = parent.find_next_sibling() if parent else None
        data['sold_price'] = _parse_price(
            price_sibling.get_text(strip=True) if price_sibling else None
        )
    else:
        data['sold_price'] = None

    # Agent name & agency
    agent_section = soup.find('div', {'data-testid': re.compile(r'broker|agent|megler', re.I)}) or \
                    soup.find('section', class_=re.compile(r'broker|agent|megler', re.I))
    if agent_section:
        name_tag = agent_section.find('span', class_=re.compile(r'name|navn', re.I)) or \
                   agent_section.find('strong')
        data['agent_name'] = name_tag.get_text(strip=True) if name_tag else None
        agency_tag = agent_section.find('span', class_=re.compile(r'company|firm|byrå', re.I))
        data['agency_name'] = agency_tag.get_text(strip=True) if agency_tag else None
    else:
        data['agent_name'] = None
        data['agency_name'] = None

    # Property type
    type_tag = soup.find(string=re.compile(r'boligtype|eiendomstype', re.I))
    if type_tag:
        parent = type_tag.find_parent()
        sibling = parent.find_next_sibling() if parent else None
        data['property_type'] = sibling.get_text(strip=True) if sibling else None
    else:
        data['property_type'] = None

    # Sold date
    date_tag = soup.find(string=re.compile(r'solgt\s+\d{1,2}\.|overtakelse', re.I))
    data['sold_date'] = date_tag.strip() if date_tag else None

    return data


def _parse_search_page(soup: BeautifulSoup) -> list[dict]:
    """Extract listing stubs (finn_id + url) from a search results page."""
    listings = []
    # Finn.no article cards in search results
    for article in soup.find_all('article', attrs={'data-testid': re.compile(r'ad-card|result', re.I)}):
        link = article.find('a', href=True)
        if not link:
            continue
        href = link['href']
        if '/realestate/' not in href and '/eiendom/' not in href:
            continue
        # Extract Finn ID from URL
        m = re.search(r'/(\d{8,})', href)
        if not m:
            continue
        finn_id = m.group(1)
        full_url = href if href.startswith('http') else BASE_URL + href
        listings.append({'finn_id': finn_id, 'url': full_url})
    return listings


def scrape_sold_listings(pages: int = 5, municipality: str = None) -> int:
    """
    Scrape up to `pages` pages of sold listings from Finn.no.
    Returns the count of new listings saved.
    """
    init_db()
    session = Session()
    saved = 0

    try:
        for page in range(1, pages + 1):
            params = {'page': page}
            if municipality:
                params['location'] = municipality

            log.info(f'Fetching sold listings page {page}...')
            resp = _get(SOLD_URL, params=params)
            if not resp:
                break

            soup = BeautifulSoup(resp.text, 'lxml')
            stubs = _parse_search_page(soup)

            if not stubs:
                log.info('No more listings found, stopping.')
                break

            log.info(f'Found {len(stubs)} listings on page {page}')

            for stub in stubs:
                # Skip if already in DB
                exists = session.query(Listing).filter_by(finn_id=stub['finn_id']).first()
                if exists:
                    log.debug(f'Skipping known listing {stub["finn_id"]}')
                    continue

                time.sleep(REQUEST_DELAY)
                data = _parse_listing_page(stub['finn_id'], stub['url'])
                if not data:
                    continue

                # Only store if we have at least a price
                if data.get('asking_price') or data.get('sold_price'):
                    delta = None
                    if data.get('asking_price') and data.get('sold_price'):
                        delta = (data['sold_price'] - data['asking_price']) / data['asking_price'] * 100

                    listing = Listing(
                        finn_id=data['finn_id'],
                        address=data.get('address'),
                        municipality=data.get('municipality'),
                        asking_price=data.get('asking_price'),
                        sold_price=data.get('sold_price'),
                        delta_percent=round(delta, 2) if delta is not None else None,
                        agent_name=data.get('agent_name'),
                        agency_name=data.get('agency_name'),
                        property_type=data.get('property_type'),
                        sold_date=data.get('sold_date'),
                        scraped_at=datetime.utcnow(),
                    )
                    try:
                        session.add(listing)
                        session.commit()
                        saved += 1
                        log.info(f'Saved listing {stub["finn_id"]} '
                                 f'(asking={data.get("asking_price")}, '
                                 f'sold={data.get("sold_price")}, '
                                 f'agent={data.get("agent_name")})')
                    except IntegrityError:
                        session.rollback()
                        log.debug(f'Duplicate listing {stub["finn_id"]} skipped')

            time.sleep(REQUEST_DELAY)

    finally:
        session.close()

    log.info(f'Scrape complete. Saved {saved} new listings.')
    return saved


def seed_demo_data():
    """
    Insert realistic demo data so the UI works without live scraping.
    Agents and prices are fictional.
    """
    import random
    init_db()
    session = Session()

    agents = [
        ('Kari Nordmann', 'EiendomsMegler 1'),
        ('Ole Hansen', 'DNB Eiendom'),
        ('Ingrid Berg', 'Privatmegleren'),
        ('Lars Johansen', 'Krogsveen'),
        ('Tone Andersen', 'Aktiv Eiendomsmegling'),
        ('Bjørn Dahl', 'EiendomsMegler 1'),
        ('Silje Moen', 'Sem & Johnsen'),
        ('Marius Kvam', 'DNB Eiendom'),
        ('Astrid Lund', 'Privatmegleren'),
        ('Geir Nilsen', 'Krogsveen'),
        ('Hanne Eriksen', 'Nordvik'),
        ('Trond Sørensen', 'Nordvik'),
    ]
    municipalities = ['Oslo', 'Bergen', 'Trondheim', 'Stavanger', 'Tromsø']
    property_types = ['Leilighet', 'Enebolig', 'Rekkehus', 'Tomannsbolig']

    random.seed(42)
    saved = 0
    for i in range(200):
        agent_name, agency_name = random.choice(agents)
        # Different agents have different tendencies
        agent_bias = {
            'Kari Nordmann': 1.5,
            'Ole Hansen': 4.2,
            'Ingrid Berg': 2.1,
            'Lars Johansen': 0.8,
            'Tone Andersen': 6.3,
            'Bjørn Dahl': 3.0,
            'Silje Moen': 1.2,
            'Marius Kvam': 5.1,
            'Astrid Lund': 2.7,
            'Geir Nilsen': 0.5,
            'Hanne Eriksen': 3.8,
            'Trond Sørensen': 7.2,
        }.get(agent_name, 3.0)

        asking = random.randint(2_000_000, 12_000_000)
        # Sold price = asking + bias% + random noise
        delta_pct = agent_bias + random.gauss(0, 2.0)
        sold = int(asking * (1 + delta_pct / 100))

        finn_id = f'demo{i:05d}'
        exists = session.query(Listing).filter_by(finn_id=finn_id).first()
        if exists:
            continue

        listing = Listing(
            finn_id=finn_id,
            address=f'Testveien {random.randint(1, 200)}, {random.choice(municipalities)}',
            municipality=random.choice(municipalities),
            asking_price=float(asking),
            sold_price=float(sold),
            delta_percent=round(delta_pct, 2),
            agent_name=agent_name,
            agency_name=agency_name,
            property_type=random.choice(property_types),
            sold_date=f'2024-{random.randint(1,12):02d}-{random.randint(1,28):02d}',
            scraped_at=datetime.utcnow(),
        )
        session.add(listing)
        saved += 1

    session.commit()
    session.close()
    log.info(f'Seeded {saved} demo listings.')
    return saved


if __name__ == '__main__':
    import sys
    if '--demo' in sys.argv:
        seed_demo_data()
    else:
        pages = int(sys.argv[1]) if len(sys.argv) > 1 else 3
        scrape_sold_listings(pages=pages)
