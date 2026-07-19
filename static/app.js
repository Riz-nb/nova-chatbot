const newChatButton = document.getElementById("new-chat-button");
const chatList = document.getElementById("chat-list");
const currentChatTitle = document.getElementById(
    "current-chat-title"
);
const messagesContainer = document.getElementById("messages");
const messageForm = document.getElementById("message-form");
const messageInput = document.getElementById("message-input");
const sendButton = document.getElementById("send-button");

let chats = [];
let activeChatId = null;
let isSending = false;


function generateId() {
    if (window.crypto && crypto.randomUUID) {
        return crypto.randomUUID();
    }

    return `id-${Date.now()}-${Math.random()
        .toString(16)
        .slice(2)}`;
}


function getClientId() {
    let clientId = localStorage.getItem("nova_client_id");

    if (!clientId) {
        clientId = generateId();
        localStorage.setItem("nova_client_id", clientId);
    }

    return clientId;
}


const clientId = getClientId();


function apiFetch(url, options = {}) {
    return fetch(url, {
        ...options,
        headers: {
            "X-Client-ID": clientId,
            ...(options.headers || {})
        }
    });
}


function getActiveChat() {
    return chats.find((chat) => chat.id === activeChatId);
}


function makeTitle(message) {
    const cleanTitle = message.replace(/\s+/g, " ").trim();

    if (cleanTitle.length > 32) {
        return `${cleanTitle.slice(0, 32)}...`;
    }

    return cleanTitle || "New Chat";
}


function addMessageToScreen(role, content) {
    const messageElement = document.createElement("div");
    messageElement.className = `message ${role}`;

    const avatarElement = document.createElement("div");
    avatarElement.className = "message-avatar";

    if (role === "assistant") {
        avatarElement.textContent = "N";
    } else if (role === "user") {
        avatarElement.textContent = "You";
    }

    const contentElement = document.createElement("div");
    contentElement.className = "message-content";
    contentElement.textContent = content;

    messageElement.appendChild(avatarElement);
    messageElement.appendChild(contentElement);

    messagesContainer.appendChild(messageElement);
    messagesContainer.scrollTop = messagesContainer.scrollHeight;
}


function renderEmptyState() {
    messagesContainer.innerHTML = `
        <div class="empty-state">
            <div class="empty-icon">✦</div>
            <h3>How can I help you?</h3>
            <p>
                Messages in this conversation share context.
                Other chat tabs remain separate.
            </p>
        </div>
    `;
}


function renderMessages() {
    messagesContainer.innerHTML = "";

    const activeChat = getActiveChat();

    if (!activeChat || activeChat.messages.length === 0) {
        renderEmptyState();
        return;
    }

    for (const message of activeChat.messages) {
        addMessageToScreen(message.role, message.content);
    }
}


function renderChatList() {
    chatList.innerHTML = "";

    for (const chat of chats) {
        const item = document.createElement("div");
        item.className = "chat-item";

        if (chat.id === activeChatId) {
            item.classList.add("active");
        }

        const tabButton = document.createElement("button");
        tabButton.type = "button";
        tabButton.className = "chat-tab";
        tabButton.textContent = chat.title;
        tabButton.title = chat.title;

        tabButton.addEventListener("click", async () => {
            await openChat(chat.id);
        });

        const deleteButton = document.createElement("button");
        deleteButton.type = "button";
        deleteButton.className = "delete-chat-button";
        deleteButton.textContent = "✕";
        deleteButton.title = "Delete chat";

        deleteButton.addEventListener("click", async (event) => {
            event.stopPropagation();
            await deleteChat(chat.id);
        });

        item.appendChild(tabButton);
        item.appendChild(deleteButton);
        chatList.appendChild(item);
    }
}


async function loadChats() {
    const response = await apiFetch("/tabs");
    const data = await response.json();

    if (!response.ok) {
        throw new Error(data.detail || "Could not load chats.");
    }

    chats = data.map((chat) => ({
        ...chat,
        messages: []
    }));

    if (chats.length === 0) {
        await createNewChat();
        return;
    }

    await openChat(chats[0].id);
}


async function openChat(chatId) {
    const response = await apiFetch(
        `/tabs/${encodeURIComponent(chatId)}`
    );

    const data = await response.json();

    if (!response.ok) {
        throw new Error(data.detail || "Could not open chat.");
    }

    const chatIndex = chats.findIndex(
        (chat) => chat.id === chatId
    );

    const loadedChat = {
        id: data.id,
        title: data.title,
        created_at: data.created_at,
        updated_at: data.updated_at,
        messages: data.messages
    };

    if (chatIndex >= 0) {
        chats[chatIndex] = loadedChat;
    } else {
        chats.unshift(loadedChat);
    }

    activeChatId = chatId;
    currentChatTitle.textContent = loadedChat.title;

    renderChatList();
    renderMessages();
    messageInput.focus();
}


async function createNewChat() {
    const tabId = generateId();

    newChatButton.disabled = true;

    try {
        const response = await apiFetch("/tabs", {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                tab_id: tabId
            })
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(
                data.detail || "The chat could not be created."
            );
        }

        const chat = {
            id: data.id,
            title: data.title,
            created_at: data.created_at,
            updated_at: data.updated_at,
            messages: []
        };

        chats.unshift(chat);
        activeChatId = chat.id;
        currentChatTitle.textContent = chat.title;

        renderChatList();
        renderMessages();
        messageInput.focus();
    } catch (error) {
        alert(error.message);
    } finally {
        newChatButton.disabled = false;
    }
}


async function saveChatTitle(chatId, title) {
    const response = await apiFetch(
        `/tabs/${encodeURIComponent(chatId)}`,
        {
            method: "PATCH",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                title
            })
        }
    );

    const data = await response.json();

    if (!response.ok) {
        throw new Error(
            data.detail || "The title could not be saved."
        );
    }
}


async function deleteChat(chatId) {
    const chat = chats.find((item) => item.id === chatId);

    if (!chat) {
        return;
    }

    const confirmed = window.confirm(
        `Delete "${chat.title}"?\n\nThis action cannot be undone.`
    );

    if (!confirmed) {
        return;
    }

    try {
        const response = await apiFetch(
            `/tabs/${encodeURIComponent(chatId)}`,
            {
                method: "DELETE"
            }
        );

        const data = await response.json();

        if (!response.ok) {
            throw new Error(
                data.detail || "The chat could not be deleted."
            );
        }

        chats = chats.filter((item) => item.id !== chatId);

        if (activeChatId === chatId) {
            activeChatId = null;
        }

        if (chats.length === 0) {
            await createNewChat();
        } else {
            await openChat(chats[0].id);
        }
    } catch (error) {
        alert(error.message);
    }
}


async function sendMessage(message) {
    const activeChat = getActiveChat();

    if (!activeChat || isSending) {
        return;
    }

    const requestChatId = activeChat.id;
    const isFirstMessage = activeChat.messages.length === 0;

    activeChat.messages.push({
        role: "user",
        content: message
    });

    if (isFirstMessage) {
        activeChat.title = makeTitle(message);
        currentChatTitle.textContent = activeChat.title;
        renderChatList();

        try {
            await saveChatTitle(
                activeChat.id,
                activeChat.title
            );
        } catch (error) {
            console.error(error);
        }
    }

    renderMessages();

    isSending = true;
    sendButton.disabled = true;
    messageInput.disabled = true;

    addMessageToScreen("system", "Nova is thinking...");

    try {
        const response = await apiFetch("/chat", {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                tab_id: requestChatId,
                message
            })
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(
                data.detail || "The chatbot could not respond."
            );
        }

        const requestedChat = chats.find(
            (chat) => chat.id === requestChatId
        );

        if (requestedChat) {
            requestedChat.messages.push({
                role: "assistant",
                content: data.answer
            });
        }

        if (activeChatId === requestChatId) {
            renderMessages();
        }
    } catch (error) {
        const requestedChat = chats.find(
            (chat) => chat.id === requestChatId
        );

        if (requestedChat) {
            requestedChat.messages.push({
                role: "system",
                content: `Error: ${error.message}`
            });
        }

        if (activeChatId === requestChatId) {
            renderMessages();
        }
    } finally {
        isSending = false;
        sendButton.disabled = false;
        messageInput.disabled = false;
        messageInput.focus();
    }
}


function resizeTextarea() {
    messageInput.style.height = "auto";

    messageInput.style.height = `${Math.min(
        messageInput.scrollHeight,
        180
    )}px`;
}


newChatButton.addEventListener("click", createNewChat);


messageForm.addEventListener("submit", async (event) => {
    event.preventDefault();

    const message = messageInput.value.trim();

    if (!message || isSending) {
        return;
    }

    messageInput.value = "";
    resizeTextarea();

    await sendMessage(message);
});


messageInput.addEventListener("input", resizeTextarea);


messageInput.addEventListener("keydown", (event) => {
    if (
        event.key === "Enter" &&
        !event.shiftKey &&
        !event.isComposing
    ) {
        event.preventDefault();
        messageForm.requestSubmit();
    }
});


loadChats().catch((error) => {
    console.error(error);
    alert(error.message);
});