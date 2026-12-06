"""
Axon Backend — Graph Router
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from database.db import get_db
from modules.transaction_graph import build_graph

router = APIRouter()


@router.get("/{address}")
async def get_graph(address: str, hops: int = Query(2, ge=1, le=3), db: Session = Depends(get_db)):
    return await build_graph(address, hops=hops, db=db)
