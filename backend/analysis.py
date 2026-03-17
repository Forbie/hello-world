"""
Aggregate listing data into per-agent statistics.
"""
from sqlalchemy import func, text
from models import Session, Listing


def get_agent_stats(min_listings: int = 3):
    """Return agent stats sorted by avg_delta_percent (closest to 0 = most accurate)."""
    session = Session()
    try:
        rows = (
            session.query(
                Listing.agent_name,
                Listing.agency_name,
                func.count(Listing.id).label('listing_count'),
                func.avg(Listing.delta_percent).label('avg_delta'),
                func.min(Listing.delta_percent).label('min_delta'),
                func.max(Listing.delta_percent).label('max_delta'),
            )
            .filter(
                Listing.asking_price.isnot(None),
                Listing.sold_price.isnot(None),
                Listing.agent_name.isnot(None),
            )
            .group_by(Listing.agent_name, Listing.agency_name)
            .having(func.count(Listing.id) >= min_listings)
            .all()
        )

        result = []
        for r in rows:
            result.append({
                'agent_name': r.agent_name,
                'agency_name': r.agency_name,
                'listing_count': r.listing_count,
                'avg_delta': round(r.avg_delta, 2) if r.avg_delta is not None else None,
                'min_delta': round(r.min_delta, 2) if r.min_delta is not None else None,
                'max_delta': round(r.max_delta, 2) if r.max_delta is not None else None,
                'accuracy_score': round(abs(r.avg_delta), 2) if r.avg_delta is not None else None,
            })

        # Sort by accuracy_score ascending (lowest absolute delta = most accurate)
        result.sort(key=lambda x: x['accuracy_score'] if x['accuracy_score'] is not None else 999)
        return result
    finally:
        session.close()


def get_market_summary():
    """Return overall market delta statistics."""
    session = Session()
    try:
        total = session.query(func.count(Listing.id)).scalar()
        avg_delta = session.query(func.avg(Listing.delta_percent)).filter(
            Listing.delta_percent.isnot(None)
        ).scalar()
        agent_count = session.query(func.count(func.distinct(Listing.agent_name))).filter(
            Listing.agent_name.isnot(None)
        ).scalar()
        agency_count = session.query(func.count(func.distinct(Listing.agency_name))).filter(
            Listing.agency_name.isnot(None)
        ).scalar()

        return {
            'total_listings': total,
            'avg_market_delta': round(avg_delta, 2) if avg_delta else None,
            'agent_count': agent_count,
            'agency_count': agency_count,
        }
    finally:
        session.close()


def get_recent_listings(limit: int = 50):
    """Return the most recently scraped listings."""
    session = Session()
    try:
        rows = (
            session.query(Listing)
            .filter(Listing.asking_price.isnot(None), Listing.sold_price.isnot(None))
            .order_by(Listing.scraped_at.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                'finn_id': r.finn_id,
                'address': r.address,
                'municipality': r.municipality,
                'asking_price': r.asking_price,
                'sold_price': r.sold_price,
                'delta_percent': r.delta_percent,
                'agent_name': r.agent_name,
                'agency_name': r.agency_name,
                'property_type': r.property_type,
                'sold_date': r.sold_date,
            }
            for r in rows
        ]
    finally:
        session.close()
