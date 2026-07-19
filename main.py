import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from openai import OpenAI
from pydantic import BaseModel, Field
from sqlmodel import Field as SQLField
from sqlmodel import Session, SQLModel, create_engine, select


load_dotenv()


# ---------------------------------------------------------
# Configuration
# ---------------------------------------------------------

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./chatbot.db")

if not OPENAI_API_KEY:
    raise RuntimeError(
        "OPENAI_API_KEY was not found. Check your .env file."
    )

# Railway may provide a URL beginning with postgres:// or postgresql://.
# SQLAlchemy with psycopg uses postgresql+psycopg://.
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace(
        "postgres://",
        "postgresql+psycopg://",
        1,
    )
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace(
        "postgresql://",
        "postgresql+psycopg://",
        1,
    )


connect_args = {}

if DATABASE_URL.startswith("sqlite"):
    connect_args = {
        "check_same_thread": False,
    }


engine = create_engine(
    DATABASE_URL,
    echo=False,
    connect_args=connect_args,
)

client = OpenAI(api_key=OPENAI_API_KEY)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------
# Database tables
# ---------------------------------------------------------

class Chat(SQLModel, table=True):
    id: str = SQLField(primary_key=True, max_length=100)
    client_id: str = SQLField(index=True, max_length=100)
    title: str = SQLField(default="New Chat", max_length=200)

    conversation_id: str = SQLField(
        unique=True,
        index=True,
        max_length=200,
    )

    created_at: datetime = SQLField(default_factory=utc_now)
    updated_at: datetime = SQLField(default_factory=utc_now)


class Message(SQLModel, table=True):
    id: int | None = SQLField(default=None, primary_key=True)

    chat_id: str = SQLField(
        foreign_key="chat.id",
        index=True,
        max_length=100,
    )

    role: str = SQLField(max_length=20)
    content: str
    created_at: datetime = SQLField(default_factory=utc_now)


# ---------------------------------------------------------
# API schemas
# ---------------------------------------------------------

class CreateTabRequest(BaseModel):
    tab_id: str = Field(min_length=1, max_length=100)


class UpdateTabRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ChatRequest(BaseModel):
    tab_id: str = Field(min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=10_000)


class ChatResponse(BaseModel):
    tab_id: str
    answer: str


class MessageResponse(BaseModel):
    role: str
    content: str
    created_at: datetime


class TabResponse(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class TabDetailResponse(TabResponse):
    messages: list[MessageResponse]


# ---------------------------------------------------------
# Application startup
# ---------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    SQLModel.metadata.create_all(engine)
    yield


app = FastAPI(
    title="Nova Chat API",
    lifespan=lifespan,
)

app.mount(
    "/static",
    StaticFiles(directory=STATIC_DIR),
    name="static",
)


# ---------------------------------------------------------
# Dependencies
# ---------------------------------------------------------

def get_session():
    with Session(engine) as session:
        yield session


SessionDependency = Annotated[
    Session,
    Depends(get_session),
]


def get_client_id(
    x_client_id: Annotated[
        str | None,
        Header(alias="X-Client-ID"),
    ] = None,
) -> str:
    if not x_client_id:
        raise HTTPException(
            status_code=400,
            detail="X-Client-ID header is required.",
        )

    if len(x_client_id) > 100:
        raise HTTPException(
            status_code=400,
            detail="Invalid client ID.",
        )

    return x_client_id


ClientIdDependency = Annotated[
    str,
    Depends(get_client_id),
]


def find_owned_chat(
    session: Session,
    tab_id: str,
    client_id: str,
) -> Chat:
    statement = select(Chat).where(
        Chat.id == tab_id,
        Chat.client_id == client_id,
    )

    chat = session.exec(statement).first()

    if not chat:
        raise HTTPException(
            status_code=404,
            detail="This chat does not exist.",
        )

    return chat


# ---------------------------------------------------------
# Frontend
# ---------------------------------------------------------

@app.get("/", include_in_schema=False)
def home():
    return FileResponse(STATIC_DIR / "index.html")


# ---------------------------------------------------------
# Chat tab endpoints
# ---------------------------------------------------------

@app.get("/tabs", response_model=list[TabResponse])
def list_tabs(
    session: SessionDependency,
    client_id: ClientIdDependency,
):
    statement = (
        select(Chat)
        .where(Chat.client_id == client_id)
        .order_by(Chat.updated_at.desc())
    )

    return list(session.exec(statement).all())


@app.get("/tabs/{tab_id}", response_model=TabDetailResponse)
def get_tab(
    tab_id: str,
    session: SessionDependency,
    client_id: ClientIdDependency,
):
    chat = find_owned_chat(
        session=session,
        tab_id=tab_id,
        client_id=client_id,
    )

    message_statement = (
        select(Message)
        .where(Message.chat_id == tab_id)
        .order_by(Message.created_at.asc())
    )

    messages = list(session.exec(message_statement).all())

    return TabDetailResponse(
        id=chat.id,
        title=chat.title,
        created_at=chat.created_at,
        updated_at=chat.updated_at,
        messages=[
            MessageResponse(
                role=message.role,
                content=message.content,
                created_at=message.created_at,
            )
            for message in messages
        ],
    )


@app.post("/tabs", response_model=TabResponse)
def create_tab(
    request: CreateTabRequest,
    session: SessionDependency,
    client_id: ClientIdDependency,
):
    existing_chat = session.get(Chat, request.tab_id)

    if existing_chat:
        if existing_chat.client_id != client_id:
            raise HTTPException(
                status_code=409,
                detail="This tab ID is already in use.",
            )

        return existing_chat

    try:
        conversation = client.conversations.create()

        chat = Chat(
            id=request.tab_id,
            client_id=client_id,
            conversation_id=conversation.id,
        )

        session.add(chat)
        session.commit()
        session.refresh(chat)

        return chat

    except Exception as error:
        session.rollback()

        print(
            f"Create-tab error: "
            f"{type(error).__name__}: {error}"
        )

        raise HTTPException(
            status_code=500,
            detail="The chat tab could not be created.",
        ) from error


@app.patch("/tabs/{tab_id}", response_model=TabResponse)
def update_tab(
    tab_id: str,
    request: UpdateTabRequest,
    session: SessionDependency,
    client_id: ClientIdDependency,
):
    chat = find_owned_chat(
        session=session,
        tab_id=tab_id,
        client_id=client_id,
    )

    chat.title = request.title.strip()
    chat.updated_at = utc_now()

    session.add(chat)
    session.commit()
    session.refresh(chat)

    return chat


@app.delete("/tabs/{tab_id}")
def delete_tab(
    tab_id: str,
    session: SessionDependency,
    client_id: ClientIdDependency,
):
    chat = find_owned_chat(
        session=session,
        tab_id=tab_id,
        client_id=client_id,
    )

    message_statement = select(Message).where(
        Message.chat_id == tab_id
    )

    messages = session.exec(message_statement).all()

    try:
        # Remove the saved OpenAI conversation as well.
        client.conversations.delete(chat.conversation_id)
    except Exception as error:
        # We still delete the local chat if OpenAI cleanup fails.
        print(
            f"OpenAI conversation deletion warning: "
            f"{type(error).__name__}: {error}"
        )

    for message in messages:
        session.delete(message)

    session.delete(chat)
    session.commit()

    return {
        "status": "success",
        "message": "Chat deleted.",
        "tab_id": tab_id,
    }


# ---------------------------------------------------------
# Message endpoint
# ---------------------------------------------------------

@app.post("/chat", response_model=ChatResponse)
def send_chat_message(
    request: ChatRequest,
    session: SessionDependency,
    client_id: ClientIdDependency,
):
    chat = find_owned_chat(
        session=session,
        tab_id=request.tab_id,
        client_id=client_id,
    )

    user_message = Message(
        chat_id=chat.id,
        role="user",
        content=request.message,
    )

    session.add(user_message)
    session.commit()

    try:
        response = client.responses.create(
            model="gpt-5.6",
            conversation=chat.conversation_id,
            truncation="auto",
            input=[
                {
                    "role": "user",
                    "content": request.message,
                }
            ],
        )

        answer = response.output_text

        assistant_message = Message(
            chat_id=chat.id,
            role="assistant",
            content=answer,
        )

        chat.updated_at = utc_now()

        session.add(assistant_message)
        session.add(chat)
        session.commit()

        return ChatResponse(
            tab_id=chat.id,
            answer=answer,
        )

    except Exception as error:
        print(
            f"OpenAI error: "
            f"{type(error).__name__}: {error}"
        )

        error_message = Message(
            chat_id=chat.id,
            role="system",
            content="The chatbot could not generate a response.",
        )

        session.add(error_message)
        session.commit()

        raise HTTPException(
            status_code=500,
            detail="The chatbot could not generate a response.",
        ) from error