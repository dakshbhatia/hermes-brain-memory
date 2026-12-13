# Brain Memory for Hermes Agent

Brain lets a personal Hermes CLI session recall cited passages from earlier conversations. Connecting requires a workspace operator who can issue a Brain invitation for this profile and an explicit approval from its owner.

## Install

Use the stock Hermes plugin manager. This release was tested with Nous Research Hermes Agent v0.23.6 on macOS. The Python plugin also supports Linux. It requires an in-process personal profile and uses the Hermes web dashboard.

```sh
hermes plugins install https://github.com/dakshbhatia/hermes-brain-memory.git --ref 254bd06cb9175cc857dc394aaa5dc9ec8e00e106 --enable
```

For a named profile, pass `--profile NAME` before `plugins` and use the same profile for the dashboard and chat. Hermes treats this repository as a custom Git source. The v0.3.2 GitHub release includes a portable Git bundle of the same plugin commit, plus its SHA-256.

Version 0.3.2 brings an updated plugin to a profile that is already connected: the next time the Hermes dashboard checks the Brain connection, the Brain provider it installed earlier (0.3.0 or 0.3.1, matched file by file) is replaced with the current one. A provider Brain did not write, or one that was edited, is never replaced. Version 0.3.1 pointed a profile without Brain settings to https://api.brain.new/developers/ to get a key.

## Hermes Marketplace status

Version 0.3.2 is available as a custom Git installation. It stores its scoped approval material in the personal Hermes profile. The [official catalog’s credential policy](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/README.md#admission-policy) requires a Hermes-owned credential route for a listed plugin. Our [upstream request](https://github.com/NousResearch/hermes-agent/issues/105377#issuecomment-7434346222) tracks the supported profile-scoped credential flow needed for catalog admission.

## Connect a workspace

1. Hosted workspaces use `https://brain.new` by default. If your workspace runs a private issuer, set `BRAIN_PAIRING_ISSUER` to its HTTPS origin before starting Hermes. Local development also supports HTTP on `127.0.0.1`. [Hosted setup guide](https://brain.new/integrations/hermes/)
2. Start or restart `hermes dashboard`. The plugin creates a public setup descriptor at `$HERMES_HOME/brain-memory/setup.json`. The operator uses it to issue an invitation bound to this installation, person and project. The operator can deliver that invitation to the profile or send its private link to the intended recipient.
3. In the Hermes dashboard, choose **Add Brain** and approve the displayed workspace, person and project. If your operator sent a private link, open it in the browser holding your invitation.
4. After the issuer confirms the connection, start a new foreground `hermes --cli chat` in this profile. Save a preference in one chat, then ask about it in another. The answer depends on what the configured model does with the cited passages.

If the profile already uses another external memory provider, decide whether to switch it off in Hermes before connecting Brain.

## Network access and stored data

Enabling the plugin starts an outbound enrollment check to the configured issuer. It sends the host type, request identifier and private verifier, and confirms readiness after approval. A temporary outage backs off polling. The public setup descriptor contains a challenge. The verifier, private invitation and resulting scoped API grant stay in owner-only files under `$HERMES_HOME/brain-memory/`. The authenticated dashboard launch action can retrieve the private invitation. After approval, the plugin installs its bundled provider under `$HERMES_HOME/plugins/brain/` and asks Hermes to select it for this profile.

During eligible human turns in the local CLI, the provider queries the approved Brain API for up to 2,048 UTF-8 bytes of cited memory and includes those passages in the model context. It sends the user's message to Brain for retention after the turn. It redacts recognized credential patterns before these requests. The saved message may contain other personal information. Data sources and model recipients depend on the approved workspace and the profile's chosen models. Group chats, bot messages, slash commands, delegated runs and unattended jobs do not qualify for automatic capture. A save with an uncertain network outcome is never automatically replayed.

## Disconnect

Run `hermes memory off` in this profile to stop future automatic reads and saves. To disable the dashboard integration as well, run `hermes plugins disable brain-memory`. Ask the workspace operator to revoke the installation grant and handle any request to erase retained messages.
