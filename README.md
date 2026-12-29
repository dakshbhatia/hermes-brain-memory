# Hosted Brain memory for Hermes Agent

Brain gives AI agents memory across chats.
Watch a new chat find the right address and cite the message that changed it.

```sh
uv run https://brain.new/docs/langchain-memory.py
```

This standalone [Python demo](https://brain.new/docs/langchain-memory.py) runs locally with a scripted model and no API key. It does not connect the Hermes plugin. [Install the plugin](#install). Use `uv` with Python 3.12+ on macOS, Linux or WSL 2.

The demo edits the order. With a workspace invitation, try a follow-up in Hermes.

> Deliver the walnut desk to Harbour Lane. Ring twice.
>
> Mill Road instead.

The driver needs two words from each message. **Mill Road. Ring twice.**

Ask Hermes about the desk in a new terminal chat. Brain finds matching messages
in your workspace so Hermes can quote them with citations.

For memory on your own device, use
[local memory for Hermes](https://github.com/dakshbhatia/hermes-brain-local-memory).

## Install

Use a personal Hermes profile on macOS or Linux with in-process plugins and the
Hermes web dashboard. This command uses the Hermes plugin manager and pins the
[v0.3.7 release](https://github.com/dakshbhatia/hermes-brain-memory/releases/tag/v0.3.7)
by commit.

Enabling the plugin starts a [network check](#network-access-and-stored-data)
with the workspace issuer. The default is `https://brain.new`. If your workspace
runs a private issuer, set `BRAIN_PAIRING_ISSUER` to its HTTPS origin before
starting Hermes. Local development also supports HTTP on `127.0.0.1`.

```sh
hermes plugins install https://github.com/dakshbhatia/hermes-brain-memory.git --ref 060de3c249431a363d7fa3440bf479b8b4573b6c --enable
```

For a named profile, put `--profile NAME` before `plugins`. Use that profile for
the dashboard and chat. If another external memory provider is active, decide
whether to turn it off in Hermes before connecting Brain.

## Connect a workspace

1. Start or restart `hermes dashboard`. Brain writes a public setup request to
   `$HERMES_HOME/brain-memory/setup.json`. Your operator uses it to issue a private
   invitation for this installation, person and project.
2. Choose **Add Brain** in the dashboard. If the operator sent you a private link,
   open it in the browser holding your invitation.
3. Check the workspace, person and project before you approve.

With your approval, Brain saves your prompts in that workspace and can send
matching quotes to your Hermes model.

## Try it in two chats

Once the issuer confirms the connection, start `hermes --cli chat` in the foreground.
Send the two messages above one at a time. Wait for each reply.

Start a new chat in the same profile and ask Hermes to cite the messages it uses.

> Where should the walnut desk go instead? What should the driver do at the door?

“Walnut desk” helps Brain find the order. “Instead” helps it find the change.
If you get just the first quote, ask “What did I say instead?”

Your model decides how to use the quotes. Check the address against the second
message and the instruction to ring twice against the first.

## Control what gets saved

**Run `hermes memory off`** in this profile to stop future automatic reads and saves.
The SDK usage switch leaves the workspace connected.

- **Prompts.** Brain saves eligible messages you type in personal CLI chats. It skips
  group chats, bot messages, slash commands, delegated runs and unattended jobs.
  A hard interruption can leave a message unsaved. Brain filters automatic reminders
  from Hermes and can skip a message that starts with the same words.
- **Replies.** Saving Hermes’s final replies is off by default. To include them,
  set `BRAIN_SAVE_REPLIES=1` in your profile.
- **Attachments.** Brain saves the words you type with a picture or file. For `@file:`,
  it gets the name you typed and skips the file contents.
- **Undo.** Brain can remove restored attachment lines when the picture or recording
  and the caption match the last saved turn. If you edit the caption or change a path,
  check the whole message before resending. Remove any file paths, notes or recalled
  passages you don’t want sent to the workspace.

Undoing a message in Hermes leaves the original in Brain. To erase it, ask your
workspace operator to use the event ID with `/v1/forget` and `mode=erase`.

## Disconnect

After `hermes memory off`, run `hermes plugins disable brain-memory` to disable the
dashboard integration too. Ask your operator to revoke the installation grant and
handle requests to erase retained messages.

## Network access and stored data

**During setup**, the plugin sends the host type, request identifier and private
verifier to the configured issuer. It confirms readiness after you approve and
checks less often during an outage.

The public setup request contains a challenge. Owner-only files under
`$HERMES_HOME/brain-memory/` hold the verifier, private invitation and the API
grant for this connection. The authenticated dashboard can retrieve the private
invitation when you open it. After approval, the plugin installs its bundled
provider under `$HERMES_HOME/plugins/brain/` and asks Hermes to select it for this profile.

**During a chat**, the provider uses text from an eligible prompt to search the
approved Brain API. It puts up to 2,048 UTF-8 bytes of cited text into the model’s
context. After the turn, it sends your message to Brain for storage.
If you enabled reply capture, the provider can save the final reply after saving
your prompt. If the network leaves the outcome of a save unknown, Brain never
retries it automatically.

The provider redacts credential patterns it recognizes before those requests.
Other personal information can remain in the message. The approved workspace and
the models you select in your profile determine which sources and model providers
are involved.

## Update the plugin

Add `--force` after `--enable` in the install command. Run `hermes gateway stop`,
then reopen Hermes. Closing the window leaves the old plugin running.

Hermes treats this repository as a custom Git source. The GitHub release also
includes a portable Git bundle of the same commit and its SHA-256 checksum.

## Hermes Marketplace status

Version 0.3.7 stores the approval files in your personal Hermes profile. The
[official catalog’s credential policy](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/README.md#admission-policy)
requires Hermes to manage credentials for listed plugins. The
[upstream request](https://github.com/NousResearch/hermes-agent/issues/105377#issuecomment-7434346222)
tracks support for doing that per profile.

**Building an app?** [Install `brain-new` in your app](https://brain.new/docs/agent.md)
from PyPI or npm. In Python, import `brain`. The PyPI package named `brain` is unrelated.
Check that a fresh process can open a citation and another user sees nothing.
Leave the developer’s personal profile unchanged.
