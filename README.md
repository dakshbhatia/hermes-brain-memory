# Brain Memory for Hermes Agent · Hosted workspaces

Brain is memory for AI agents and apps: every line it recalls opens the exact words it came from.

Use this plugin when a workspace operator has invited your personal Hermes profile.
After you approve, Brain saves eligible prompts in the workspace and supplies cited
passages to your model in later CLI chats. For memory on this device without an
invitation, use [Brain Local Memory for Hermes](https://github.com/dakshbhatia/hermes-brain-local-memory).

**Adding memory to an app?** Install `brain-new` from PyPI or npm in the app.
Python imports `brain`. The PyPI package named `brain` is unrelated.
Follow the [app guide](https://brain.new/docs/agent.md) to save a message,
restart, open the citation and check that another user sees nothing.
Leave the developer’s personal profile unchanged.

**Check it after setup.** Tell Hermes “Our paper kite is named Thistle Lantern.”
Start a new chat in the same profile and ask “What did we name our paper kite?
Quote the saved message and cite it.” Compare the cited text to your first message.
The model decides how to use the passages it receives.

**Data controls.** Enabling the plugin starts an enrollment check. After approval,
your prompts go to the workspace. Saving final replies is off by default and
requires `BRAIN_SAVE_REPLIES=1`. Run `hermes memory off` to stop future automatic
reads and saves. The SDK usage switch does not disconnect a workspace.

## Install

Use the stock Hermes plugin manager. Use a personal profile with in-process plugins and the Hermes web dashboard on macOS or Linux. The command pins the [v0.3.7 release](https://github.com/dakshbhatia/hermes-brain-memory/releases/tag/v0.3.7) by commit.

```sh
hermes plugins install https://github.com/dakshbhatia/hermes-brain-memory.git --ref 060de3c249431a363d7fa3440bf479b8b4573b6c --enable
```

To update, add `--force` after `--enable`. Then run `hermes gateway stop` and open Hermes again. Closing the window alone leaves the old plugin running.

For a named profile, pass `--profile NAME` before `plugins` and use the same profile for the dashboard and chat. Hermes treats this repository as a custom Git source. The v0.3.7 GitHub release includes a portable Git bundle of the same plugin commit, plus its SHA-256.

## Hermes Marketplace status

Version 0.3.7 is available as a custom Git installation. It stores its scoped approval material in the personal Hermes profile. The [official catalog’s credential policy](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/README.md#admission-policy) requires a Hermes-owned credential route for a listed plugin. Our [upstream request](https://github.com/NousResearch/hermes-agent/issues/105377#issuecomment-7434346222) tracks the supported profile-scoped credential flow needed for catalog admission.

## Connect a workspace

1. Hosted workspaces use `https://brain.new` by default. If your workspace runs a private issuer, set `BRAIN_PAIRING_ISSUER` to its HTTPS origin before starting Hermes. Local development also supports HTTP on `127.0.0.1`.
2. Start or restart `hermes dashboard`. The plugin creates a public setup descriptor at `$HERMES_HOME/brain-memory/setup.json`. The operator uses it to issue an invitation bound to this installation, person and project. The operator can deliver that invitation to the profile or send its private link to the intended recipient.
3. In the Hermes dashboard, choose **Add Brain** and approve the displayed workspace, person and project. If your operator sent a private link, open it in the browser holding your invitation.
4. After the issuer confirms the connection, start a new foreground `hermes --cli chat` in this profile. Save a preference in one chat, then ask about it in another. The answer depends on what the configured model does with the cited passages.

If the profile already uses another external memory provider, decide whether to switch it off in Hermes before connecting Brain.

## What happens after an undo?

After an undo, Brain can remove the restored attachment lines when the picture or recording and the caption match the last saved turn. If you edit the caption or change a path, check the whole message before sending it again. Remove any file paths, notes or recalled passages you do not want sent to the workspace.

Undoing a message in Hermes leaves the original in Brain. To erase it, ask the workspace operator to use its event ID with `/v1/forget` and `mode=erase`.

## Which messages can be missed?

A hard interruption can leave a message unsaved. Brain filters out automatic reminders from Hermes. If you start a message with the same words as a reminder, Brain can skip it too.

## Network access and stored data

Enabling the plugin starts an outbound enrollment check to the configured issuer. It sends the host type, request identifier and private verifier, and confirms readiness after approval. A temporary outage backs off polling. The public setup descriptor contains a challenge. The verifier, private invitation and resulting scoped API grant stay in owner-only files under `$HERMES_HOME/brain-memory/`. The authenticated dashboard launch action can retrieve the private invitation. After approval, the plugin installs its bundled provider under `$HERMES_HOME/plugins/brain/` and asks Hermes to select it for this profile.

During eligible human turns in the local CLI, the provider queries the approved Brain API for up to 2,048 UTF-8 bytes of cited memory and includes those passages in the model context. It sends the user's message to Brain for retention after the turn. With reply capture enabled, it can also save the final reply after saving the prompt. It redacts recognized credential patterns before these requests. The saved message may contain other personal information. Data sources and model recipients depend on the approved workspace and the profile's chosen models. Group chats, bot messages, slash commands, delegated runs and unattended jobs do not qualify for automatic capture. A save with an uncertain network outcome is never automatically replayed.

## Disconnect

Run `hermes memory off` in this profile to stop future automatic reads and saves. To disable the dashboard integration as well, run `hermes plugins disable brain-memory`. Ask the workspace operator to revoke the installation grant and handle any request to erase retained messages.
