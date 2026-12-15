# Brain Memory for Hermes Agent

Recall cited passages from earlier personal Hermes CLI chats through a hosted Brain workspace. You need an invitation from the workspace operator and the profile owner’s approval. For on-device storage, use [Brain Local Memory](https://github.com/dakshbhatia/hermes-brain-local-memory).

## Install

Install [0.3.3](https://github.com/dakshbhatia/hermes-brain-memory/releases/tag/v0.3.3) in a personal Hermes profile on macOS or Linux. The plugin runs in the Hermes process and uses the web dashboard. The command pins the release because the default branch still contains an older plugin.

```sh
hermes plugins install https://github.com/dakshbhatia/hermes-brain-memory.git --ref 3ae04b34ecefb909b8886bf87a6796a3b227030b --enable
```

For a named profile, pass `--profile NAME` before `plugins`. Use the same profile for the dashboard and chat. To upgrade an existing Git installation, add `--force` before `--ref`, then restart Hermes. The release also includes a portable Git bundle and its SHA-256 checksum.

## Hermes Marketplace status

The hosted plugin is available through Git. It stores the workspace grant in your profile. [Catalog admission](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/README.md#admission-policy) depends on [Hermes support for profile-scoped grants](https://github.com/NousResearch/hermes-agent/issues/105377#issuecomment-7434346222).

## Connect a workspace

1. Hosted workspaces use `https://brain.new` by default. If your workspace runs a private issuer, set `BRAIN_PAIRING_ISSUER` to its HTTPS origin before starting Hermes. Local development also supports HTTP on `127.0.0.1`. [Hosted setup guide](https://brain.new/integrations/hermes/#connect)
2. Start or restart `hermes dashboard`. The plugin creates a public setup descriptor at `$HERMES_HOME/brain-memory/setup.json`. The operator uses it to issue an invitation bound to this installation, person and project. The operator can deliver that invitation to the profile or send its private link to the intended recipient.
3. In the Hermes dashboard, choose **Add Brain** and approve the displayed workspace, person and project. If your operator sent a private link, open it in the browser holding your invitation.
4. After the issuer confirms the connection, start a new foreground `hermes --cli chat` in this profile. Save a preference in one chat, then ask about it in another. The answer depends on what the configured model does with the cited passages.

If the profile already uses another external memory provider, decide whether to switch it off in Hermes before connecting Brain.

## Network access and stored data

Enabling the plugin starts an outbound enrollment check to the configured issuer. It sends the host type, request identifier and private verifier, and confirms readiness after approval. A temporary outage backs off polling. The public setup descriptor contains a challenge. The verifier, private invitation and resulting scoped API grant stay in owner-only files under `$HERMES_HOME/brain-memory/`. The authenticated dashboard launch action can retrieve the private invitation. After approval, the plugin installs its bundled provider under `$HERMES_HOME/plugins/brain/` and asks Hermes to select it for this profile.

For an eligible personal CLI turn, the plugin sends a search query from your prompt to the approved Brain API. Your configured model can receive up to 2,048 UTF-8 bytes of cited passages.

By default, Brain saves only your prompt after the turn. To include the final Hermes reply, set `BRAIN_SAVE_REPLIES=1` in the profile environment before starting Hermes. The plugin saves a reply only after the prompt is saved.

The plugin redacts recognized credentials before sending text. Other personal information can remain. Automatic capture excludes group chats, bot messages, slash commands, delegated runs and unattended jobs. If the outcome of a save is unknown, the plugin does not retry it automatically.

## Disconnect

Run `hermes memory off` in this profile to stop future automatic reads and saves. To disable the dashboard integration as well, run `hermes plugins disable brain-memory`. Ask the workspace operator to revoke the installation grant and handle any request to erase retained messages.
