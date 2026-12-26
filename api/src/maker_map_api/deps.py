import sqlite3
from collections.abc import Iterator
from typing import Annotated

import httpx
from fastapi import Depends, Request
from jsonschema import Draft202012Validator

from . import db
from .duty import DutyData


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    # One connection per request: sqlite3 connections must not be shared across threads.
    conn = db.connect(request.app.state.db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_validator(request: Request) -> Draft202012Validator:
    return request.app.state.validator


def get_duty_data(request: Request) -> DutyData:
    return request.app.state.duty_data


def get_llm_transport(request: Request) -> httpx.BaseTransport | None:
    return request.app.state.llm_transport


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
Validator = Annotated[Draft202012Validator, Depends(get_validator)]
Duty = Annotated[DutyData, Depends(get_duty_data)]
LlmTransport = Annotated[httpx.BaseTransport | None, Depends(get_llm_transport)]
