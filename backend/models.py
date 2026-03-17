import os
from datetime import datetime
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, Index
from sqlalchemy.orm import DeclarativeBase, sessionmaker

DB_PATH = os.path.join(os.path.dirname(__file__), '..', 'data', 'realestate.db')
engine = create_engine(f'sqlite:///{DB_PATH}', echo=False)
Session = sessionmaker(bind=engine)


class Base(DeclarativeBase):
    pass


class Listing(Base):
    __tablename__ = 'listings'

    id = Column(Integer, primary_key=True)
    finn_id = Column(String, unique=True, nullable=False)
    address = Column(String)
    municipality = Column(String)
    asking_price = Column(Float)   # prisantydning
    sold_price = Column(Float)     # final sold price
    delta_percent = Column(Float)  # (sold - asking) / asking * 100
    agent_name = Column(String)
    agency_name = Column(String)
    property_type = Column(String)
    sold_date = Column(String)
    scraped_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        Index('ix_agent_name', 'agent_name'),
        Index('ix_agency_name', 'agency_name'),
    )


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    Base.metadata.create_all(engine)


if __name__ == '__main__':
    init_db()
    print('Database initialised.')
