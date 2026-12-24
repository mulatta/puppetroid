# The tools of the MCP adapter

This page is generated from [`contract/public/mcp.json`](../../contract/public/mcp.json). Tests check the code against that file, so do not edit the page. Change the file, then run `nix run .#reference` to write the page again.

## Protocol versions

| Kind | Versions | A client of such a version |
| --- | --- | --- |
| `modern` | `2026-07-28` | sends the version and its capabilities in the `_meta` of each request, with no `initialize` and no session |
| `handshake` | `2024-11-05`, `2025-03-26`, `2025-06-18`, `2025-11-25` | opens with `initialize`, which answers the version it asked for |

## Instructions

`server/discover` and `initialize` both carry this text for the agent:

> Drive one Android phone. Read the screen with nodes first. An answer that shows a screen names it with five letters after the word Screen. Each write has the argument screen: give it the name of the newest screen you got. The write runs only when no other write ran on the phone after that screen. Its answer shows the screen after it comes to rest under a new name, for your next write: only the lines that changed since the screen you named when they are few, or the whole screen. When the answer to a write never came, repeat it with the same screen: two writes never run on one screen. Name the node of a write by its ref, the number in brackets on a screen you read, or by a selector.

## Tools

`tools/list` answers these tools.

### `nodes`

Read the window in front, in document order: a line for each node that can be tapped, edited or checked, with its role (button, textbox, checkbox or switch), its name, a number in brackets and its states, and a line for each text or image outside such a node. A button without a name of its own is named by the texts inside it. hint names a node that has no name by its resource ID. The number is the node's ref, which click, long_click, set_text and swipe take, and the node keeps it in later reads. A node that acts has no number when no selector names it or a text inside it alone: name it by a selector instead. The first line names the screen, and a write takes that name as screen. Each write shows the screen after it in these lines under a new name: only the lines that changed since the screen you named, marked - and +, when they are fewer than half of it and the app in front is the same, or else the whole screen. A name lasts until the next write.

| Argument | Type | Required | Limits | Description |
| --- | --- | --- | --- | --- |
| `within` | object | no |  | a selector, with the same fields, of a node that holds this one |

### `click`

Tap the node of ref, or the one node that the selector names.

| Argument | Type | Required | Limits | Description |
| --- | --- | --- | --- | --- |
| `screen` | string | yes |  | the newest screen you got: the five letters after Screen in the answer that showed it |
| `ref` | integer | no | at least 1 | the number in brackets of a node on a screen you read, in place of a selector |
| `text` | string | no |  | the node's text |
| `description` | string | no |  | the node's content description |
| `resourceId` | string | no |  | the node's resource ID |
| `className` | string | no |  | the node's full class name |
| `packageName` | string | no |  |  |
| `instance` | integer | no | at least 0 | which of several matches, in the order of nodes, from 0 |
| `within` | object | no |  | a selector, with the same fields, of a node that holds this one |
| `full` | boolean | no | false by default | show the whole screen after the write, not only the lines that changed |

### `long_click`

Press the node of ref, or the one node that the selector names, for a second.

| Argument | Type | Required | Limits | Description |
| --- | --- | --- | --- | --- |
| `screen` | string | yes |  | the newest screen you got: the five letters after Screen in the answer that showed it |
| `ref` | integer | no | at least 1 | the number in brackets of a node on a screen you read, in place of a selector |
| `text` | string | no |  | the node's text |
| `description` | string | no |  | the node's content description |
| `resourceId` | string | no |  | the node's resource ID |
| `className` | string | no |  | the node's full class name |
| `packageName` | string | no |  |  |
| `instance` | integer | no | at least 0 | which of several matches, in the order of nodes, from 0 |
| `within` | object | no |  | a selector, with the same fields, of a node that holds this one |
| `full` | boolean | no | false by default | show the whole screen after the write, not only the lines that changed |

### `set_text`

Replace the content of the field of ref, or of the one field that the selector names. A selector names the field by resourceId, description, className, instance or within, since text is what goes in.

| Argument | Type | Required | Limits | Description |
| --- | --- | --- | --- | --- |
| `screen` | string | yes |  | the newest screen you got: the five letters after Screen in the answer that showed it |
| `ref` | integer | no | at least 1 | the number in brackets of a node on a screen you read, in place of a selector |
| `description` | string | no |  | the node's content description |
| `resourceId` | string | no |  | the node's resource ID |
| `className` | string | no |  | the node's full class name |
| `packageName` | string | no |  |  |
| `instance` | integer | no | at least 0 | which of several matches, in the order of nodes, from 0 |
| `within` | object | no |  | a selector, with the same fields, of a node that holds this one |
| `text` | string | yes |  | the text to put in |
| `full` | boolean | no | false by default | show the whole screen after the write, not only the lines that changed |

### `wait`

Wait until the node that the selector names is present, or absent with exists false, and say which it is at the end. It shows no screen: the next write takes the name of the last one you got.

| Argument | Type | Required | Limits | Description |
| --- | --- | --- | --- | --- |
| `text` | string | no |  | the node's text |
| `description` | string | no |  | the node's content description |
| `resourceId` | string | no |  | the node's resource ID |
| `className` | string | no |  | the node's full class name |
| `packageName` | string | no |  |  |
| `instance` | integer | no | at least 0 | which of several matches, in the order of nodes, from 0 |
| `within` | object | no |  | a selector, with the same fields, of a node that holds this one |
| `exists` | boolean | no | true by default |  |
| `timeout` | number | no | at least 0, 10 by default |  |

### `wait_idle`

Wait until the screen comes to rest, when no window has changed for a second, and say whether it did before the timeout. A list or a web page may draw for seconds after its screen opens. It shows no screen: read with nodes after it to see one.

| Argument | Type | Required | Limits | Description |
| --- | --- | --- | --- | --- |
| `timeout` | number | no | at least 0, 10 by default |  |

### `scroll`

Scroll the list that container names until the node that the selector names is in view, and say whether it is. A node out of view is not in nodes. The list first scrolls back to its beginning unless the node is in view already, and it goes at most 30 swipes each way. A list that scrolls sideways, such as a row of cards or a pager, needs direction horizontal.

| Argument | Type | Required | Limits | Description |
| --- | --- | --- | --- | --- |
| `screen` | string | yes |  | the newest screen you got: the five letters after Screen in the answer that showed it |
| `text` | string | no |  | the node's text |
| `description` | string | no |  | the node's content description |
| `resourceId` | string | no |  | the node's resource ID |
| `className` | string | no |  | the node's full class name |
| `packageName` | string | no |  |  |
| `instance` | integer | no | at least 0 | which of several matches, in the order of nodes, from 0 |
| `within` | object | no |  | a selector, with the same fields, of a node that holds this one |
| `container` | object | yes |  | a selector, with the same fields, of the list |
| `direction` | string | no | one of `vertical`, `horizontal`, "vertical" by default |  |
| `full` | boolean | no | false by default | show the whole screen after the write, not only the lines that changed |

### `swipe`

Swipe once across the node of ref, or the one node that the selector names, such as a pager, a row of cards or a list. direction is the way the finger moves: left brings in what lies to the right, such as the next page, and up brings in what lies below. The swipe spans the node it names, so name the list by resourceId or className for a full swipe; a text inside it gets a swipe as short as the text. To bring a node you can name into view, use scroll.

| Argument | Type | Required | Limits | Description |
| --- | --- | --- | --- | --- |
| `screen` | string | yes |  | the newest screen you got: the five letters after Screen in the answer that showed it |
| `ref` | integer | no | at least 1 | the number in brackets of a node on a screen you read, in place of a selector |
| `text` | string | no |  | the node's text |
| `description` | string | no |  | the node's content description |
| `resourceId` | string | no |  | the node's resource ID |
| `className` | string | no |  | the node's full class name |
| `packageName` | string | no |  |  |
| `instance` | integer | no | at least 0 | which of several matches, in the order of nodes, from 0 |
| `within` | object | no |  | a selector, with the same fields, of a node that holds this one |
| `direction` | string | yes | one of `left`, `right`, `up`, `down` |  |
| `full` | boolean | no | false by default | show the whole screen after the write, not only the lines that changed |

### `info`

Say the window's size in pixels, its rotation in quarter turns, and the package of the app in front. It shows no screen: a write still needs the name of one.

It takes no arguments.

### `press`

Press a key.

| Argument | Type | Required | Limits | Description |
| --- | --- | --- | --- | --- |
| `screen` | string | yes |  | the newest screen you got: the five letters after Screen in the answer that showed it |
| `key` | string | yes | one of `home`, `back`, `enter` |  |
| `full` | boolean | no | false by default | show the whole screen after the write, not only the lines that changed |

### `app_start`

Start an app on its first screen, or open a link with url, in the app of package_name when it is given.

| Argument | Type | Required | Limits | Description |
| --- | --- | --- | --- | --- |
| `screen` | string | yes |  | the newest screen you got: the five letters after Screen in the answer that showed it |
| `package_name` | string | no |  |  |
| `url` | string | no |  | a link with its scheme, such as https: |
| `full` | boolean | no | false by default | show the whole screen after the write, not only the lines that changed |
