# KakaoTalk adapter

The adapter lets a program read and answer the KakaoTalk chats of a phone that
puppetroid manages. It reads the notifications that the official KakaoTalk app
posts, and it answers through the reply action of a notification. It opens no
chat on the phone.

Programs reach it through [the chat API](../../../../docs/reference/chat-api.md),
and agents through [the chat tools over MCP](../../../../docs/reference/chat-mcp.md).
Both come from [the chat core](../../../../docs/design/chat.md), which this
adapter shares with the SMS adapter.

## This adapter is unofficial

Kakao did not make or approve this adapter, and the project is not affiliated
with Kakao. KakaoTalk is a trademark of Kakao Corp. You follow Kakao's terms and
policies for the account that you use. Kakao can restrict an account that it
finds automated.

## What it cannot do

The adapter sees the notifications and nothing else of the chats. These limits
follow:

- **It cannot start a conversation.** It answers a chat only after the chat
  posted a notification. After puppetroid's companion app on the phone restarts,
  the adapter first needs a notification of the chat again. One that the phone
  still shows is enough. An answer waits for it for 10 minutes by default, and
  then fails with the reason `expired`.
- **It misses a chat that posts no notification.** KakaoTalk posts none for a chat
  whose notifications are off, or for the chat that is open on the phone's screen.
- **It has no history.** The messages from before the first notification stay on
  the phone. A program gets no message from before you allowed the chat for it.
- **It sends text only.**
- **It receives a single photo and no other file that people send.** Several
  photos, a video, or a document arrive as a notice. The message lists each of
  these files as `failed` with the reason `not_carried`.
- **A long text arrives cut.** A notification holds about 500 characters of it, and
  the API marks such a message as `truncated`.
- **An answer marks the chat as read.** The adapter marks no chat as read
  otherwise.
- **A sender key belongs to one chat.** The same person has another key in another
  chat, so you allow a sender for each chat.

## When the phone changes to another account

The store belongs to the first account that the adapter sees. When a notification
names another account, the adapter stops storing and sending. It reports this to
the owner as a finding, and `GET /healthz` answers 503.

To go on with the new account, empty the store as root:

```sh
systemctl stop puppetroid-kakaotalk
puppetroid-kakaotalk account reset
systemctl start puppetroid-kakaotalk
```

The reset deletes the messages, the files, and the list of allowed chats. It prints
the IDs of the chats that were allowed. Allow the chats of the new account
afterwards.
