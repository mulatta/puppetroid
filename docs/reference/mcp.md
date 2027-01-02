# The screen tools over MCP

This page is generated from [`contract/public/mcp.json`](../../contract/public/mcp.json). Tests check the code against that file, so do not edit the page. Change the file, then run `nix run .#reference` to write the page again.

## Protocol versions

| Kind | Versions | A client of such a version |
| --- | --- | --- |
| `modern` | `2026-07-28` | sends the version and its capabilities in the `_meta` of each request, with no `initialize` and no session |
| `handshake` | `2024-11-05`, `2025-03-26`, `2025-06-18`, `2025-11-25` | opens with `initialize`, which answers the version it asked for |

## Instructions

`server/discover` and `initialize` both carry this text for the agent:

> Drive one Android phone. Read the screen with nodes first. An answer that shows a screen names it with five letters after the word Screen. Each write has the argument screen: give it the name of the newest screen you got. The write runs only when no other write ran on the phone after that screen. Its answer shows the screen after it comes to rest under a new name, for your next write: only the lines that changed since the screen you named when they are few, or the whole screen. When the answer to a write never came, repeat it with the same screen: two writes never run on one screen. Name the node of a write by its ref, the number in brackets on a screen you read, or by a selector. The host may let you use some apps only, and may let you take pictures of some of these with capture, for what no node names, such as a place on a map. While another app is in front, an answer names a screen and shows nothing of the app: press home or start an app that you may use. Between two of your calls the screen is kept for you for a while, and other programs wait for it. Call done when your task on the phone ends.

## Tools

`tools/list` answers these tools.

### `nodes`

Read the window in front, in document order: a line for each node that can be tapped, edited or checked, with its role (button, textbox, checkbox or switch), its name, a number in brackets and its states, and a line for each text or image outside such a node. A button without a name of its own is named by the texts inside it. hint names a node that has no name by its resource ID. The number is the node's ref, which click, long_click, set_text and swipe take, and the node keeps it in later reads. A node that acts has no number when no selector names it or a text inside it alone: name it by a selector instead. The first line names the screen, and a write takes that name as screen. Each write shows the screen after it in these lines under a new name: only the lines that changed since the screen you named, marked - and +, when they are fewer than half of it and the app in front is the same, or else the whole screen. A name lasts until the next write.

| Argument | Type | Required | Limits | Description |
| --- | --- | --- | --- | --- |
| `within` | object | no |  | a selector, with the same fields, of a node that holds this one |

A call that worked answers this text, with the [parts](#answers) in braces:

```text
Screen {screen}:
{lines}
```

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

A call that worked answers this text, with the [parts](#answers) in braces:

```text
done. {after}
```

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

A call that worked answers this text, with the [parts](#answers) in braces:

```text
done. {after}
```

### `capture`

Take a picture of the screen, for content that nodes does not name, such as a place on a map. For anything that nodes names, use nodes and click: a ref finds its node wherever it is, and a point does not. The picture leaves out the status bar. The answer names the screen, for click_at with a point of the picture. The host allows this for some apps only, and an app can forbid it.

It takes no arguments.

A call that worked answers this text, with the [parts](#answers) in braces:

```text
Screen {screen} as a picture of {picture_width}x{picture_height} pixels, without the status bar.
```

After the text the result holds the picture: a content of the type `image` with the base64 `data` and the `mimeType` `image/jpeg`.

### `click_at`

Tap a point of the picture that capture gave you. Use click for anything that nodes names. x and y count the pixels of that picture from its upper left corner, and screen is the name in the answer of capture. Nothing is tapped when another write ran, a window opened or closed, or the phone turned after the picture. A change inside the same window is not noticed, such as a popup that the app draws itself, so take a new picture when the screen may have changed. Each tap needs a new picture too.

| Argument | Type | Required | Limits | Description |
| --- | --- | --- | --- | --- |
| `screen` | string | yes |  | the newest screen you got: the five letters after Screen in the answer that showed it |
| `x` | integer | yes | at least 0 | pixels from the left edge of the picture |
| `y` | integer | yes | at least 0 | pixels from the upper edge of the picture |
| `full` | boolean | no | false by default | show the whole screen after the write, not only the lines that changed |

A call that worked answers this text, with the [parts](#answers) in braces:

```text
done. {after}
```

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

A call that worked answers this text, with the [parts](#answers) in braces:

```text
done. {after}
```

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

A call that worked answers this text, with the [parts](#answers) in braces:

```text
{met}
```

### `wait_idle`

Wait until the screen comes to rest, when no window has changed for a second, and say whether it did before the timeout. A list or a web page may draw for seconds after its screen opens. It shows no screen: read with nodes after it to see one.

| Argument | Type | Required | Limits | Description |
| --- | --- | --- | --- | --- |
| `timeout` | number | no | at least 0, 10 by default |  |

A call that worked answers this text, with the [parts](#answers) in braces:

```text
{state}
```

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

A call that worked answers this text, with the [parts](#answers) in braces:

```text
{found}. {after}
```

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

A call that worked answers this text, with the [parts](#answers) in braces:

```text
done. {after}
```

### `info`

Say the window's size in pixels, its rotation in quarter turns, and the package of the app in front. It shows no screen: a write still needs the name of one.

It takes no arguments.

A call that worked answers this text, with the [parts](#answers) in braces:

```text
{width}x{height}, rotation {rotation}, {package} in front
```

### `press`

Press a key.

| Argument | Type | Required | Limits | Description |
| --- | --- | --- | --- | --- |
| `screen` | string | yes |  | the newest screen you got: the five letters after Screen in the answer that showed it |
| `key` | string | yes | one of `home`, `back`, `enter` |  |
| `full` | boolean | no | false by default | show the whole screen after the write, not only the lines that changed |

A call that worked answers this text, with the [parts](#answers) in braces:

```text
done. {after}
```

### `app_start`

Start an app on its first screen, or open a link with url, in the app of package_name when it is given.

| Argument | Type | Required | Limits | Description |
| --- | --- | --- | --- | --- |
| `screen` | string | yes |  | the newest screen you got: the five letters after Screen in the answer that showed it |
| `package_name` | string | no |  |  |
| `url` | string | no |  | a link with its scheme, such as https: |
| `full` | boolean | no | false by default | show the whole screen after the write, not only the lines that changed |

A call that worked answers this text, with the [parts](#answers) in braces:

```text
done. {after}
```

### `done`

Say that you are done with the phone, so that others can use its screen. Call it after the last step of your task, and before you ask a person or work for a while without the phone. Between two of your calls the screen is kept for you: other programs wait, and a file that one of them wants to send to a chat fails. That ends by itself some time after your last call. It also ends after some minutes of work in a row, so that others get their turn. You may go on after done: read the screen with nodes first. Calling it twice does no harm.

It takes no arguments.

A call that worked answers this text, with the [parts](#answers) in braces:

```text
Others may use the phone now.
```

## Answers

The result of a call that worked holds one text, and what the tool says it holds after it. A name in braces in that text stands for a part of it. A call that failed sets `isError`, and its text says why.

| Part | Kind | Limits | Description |
| --- | --- | --- | --- |
| `screen` | `string` |  | The name of the screen that the answer shows, which is five letters. Each write tool takes it as `screen`. |
| `lines` | `lines` |  | A line for each node that can be tapped, edited or checked, with its role, its name in quotes, its ref in brackets and the states that are not the default, and a line for each text or image outside such a node. It is `no node` when the window shows none. A screen whose lines take more than 3000 characters keeps the lines of its first 2400 characters and of its last 600, and between them a line that says how many lines it left out. [MCP through the gateway](../design/mcp.md) says how the gateway builds the lines. |
| `met` | `string` | one of `present`, `absent` | Whether the node that the selector names is there at the end of the wait. |
| `state` | `string` | one of `at rest`, `still changing` | Whether the screen came to rest, which it does when no window has changed for a second. |
| `found` | `string` | one of `in view`, `not in view` | Whether the node that the selector names is in view after the scroll. |
| `width` | `integer` |  | The width of the window in pixels. |
| `height` | `integer` |  | The height of the window in pixels. |
| `rotation` | `integer` |  | The rotation of the window in quarter turns. |
| `package` | `string` |  | The package of the app in front. |
| `picture_width` | `integer` |  | The width of the picture in pixels, which `x` of `click_at` counts in. |
| `picture_height` | `integer` |  | The height of the picture in pixels, which `y` of `click_at` counts in. |
| `after` | [`same`](#part-same) or [`changed`](#part-changed) or [`shown`](#part-shown) or [`too_large`](#part-too_large) or [`unread`](#part-unread) or [`hidden`](#part-hidden) |  | The screen after the write. Each write tool sends `then` `read`, so the owner reads the screen inside the write, and the answer names it for the next write. |
| `given` | `string` |  | The name of the screen that the write named in `screen`. |
| `unchanged` | `integer` |  | The number of lines of the screen after the write that the screen before it had too. |
| `changes` | `lines` |  | A line that starts with `- ` for each line that is gone, and one that starts with `+ ` for each new line, in the order of the screens. |

| Kind | A part that is |
| --- | --- |
| `string` | a text within one line |
| `integer` | a whole number in digits |
| `lines` | one or more lines of text |

### Part `same`

```text
Screen {screen} after it, {state}, shows the same lines as screen {given}.
```

No line changed since the screen that the write named.

### Part `changed`

```text
Screen {screen} after it, {state}, as changes since screen {given} (- gone, + new; {unchanged} other lines unchanged):
{changes}
```

Only the lines that changed since the screen that the write named. It comes when that answer takes at most half the characters of the whole screen's answer.

### Part `shown`

```text
Screen {screen} after it, {state}:
{lines}
```

The whole screen. It comes in every other case: when the changes take more than half the characters of this answer, when the app in front changed, when the agent did not see all lines of the screen that the write named, and with `full` true.

### Part `too_large`

```text
The screen after it is too large for one answer. Read it with nodes within a node that holds a part of it before the next write.
```

The screen is too large for one answer of the owner, so the adapter shows none. The answer names no screen, so the next write needs a read.

### Part `unread`

```text
The screen after it was not read. Read it with nodes before the next write.
```

The write ran, and the owner could not read the screen after it. The answer names no screen, so the next write needs a read.

### Part `hidden`

```text
Screen {screen} after it: an app is in front that you may not use, so nothing of it is shown. Go on from this screen with press and home, or with app_start and an app that you may use.
```

The write ran, and an app is in front that the host does not let the adapter use. The answer does not say which app it is. It names a screen without lines, which `press` with `home` and `app_start` take.
