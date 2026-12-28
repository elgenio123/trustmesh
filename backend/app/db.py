import os
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from .models import Base, Migration

def make_engine(url=None):
    url = url or os.getenv('DATABASE_URL', 'sqlite:///./.local/trustmesh.sqlite')
    options = {'connect_args': {'check_same_thread': False}} if url.startswith('sqlite') else {'pool_pre_ping': True, 'connect_args': {'options': '-c lock_timeout=5000 -c statement_timeout=15000'}}
    engine = create_engine(url, **options)
    if url.startswith('sqlite'):
        @event.listens_for(engine, 'connect')
        def sqlite_foreign_keys(connection, _):
            connection.execute('PRAGMA foreign_keys=ON')
    return engine

def migrate(engine):
    # Version 1 is a single additive schema. Never drop tables or demo/user history.
    Base.metadata.create_all(engine)
    with sessionmaker(engine).begin() as db:
        if not db.get(Migration, 1):
            db.add(Migration(version=1))
        if not db.get(Migration, 2):
            db.add(Migration(version=2))
