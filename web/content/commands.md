# Configuration

## setup

Set up ModMail.

## prefix

Change the prefix or view the current prefix.

- Usage: `[new prefix]`
- Alias: setprefix

## category

Re-create the category for the ModMail channels, or use an existing category. If an existing
category is specified, the logging channel and the tickets are moved over if the category has room
for them. Otherwise, a new category is created with the given name, or ModMail by default.

- Usage: `[category | name]`

## accessrole

Set the roles that have access to ticket related commands and replying to tickets. These roles,
along with administrators, can also view message log links. Choose them from a menu if no roles are
specified.

- Usage: `[roles]`
- Alias: modrole, supportrole

## pingrole

Set the roles mentioned when a ticket is opened. You can also use `everyone` and `here`. Choose them
from a menu if no roles are specified.

- Usage: `[roles]`
- Alias: mentionrole

## logging

Toggle ticket logging and optionally in an existing channel.

- Usage: `[channel]`
- Alias: logs

## commandonly

Toggle whether commands are required to reply to a ticket.

- Usage: `[enabled]`
- Alias: commandrequired

## blocktimeout

Toggle whether timed out members are blocked from messaging ModMail.

- Usage: `[enabled]`
- Alias: timeoutblock

## greetingmessage

Set or clear the message that is sent when a new ticket is opened. Tags \`{username}\`, \`{userid}\`
and \`{usermention}\` can be used.

- Usage: `[text]`
- Alias: welcomemessage, greetmessage

## closingmessage

Set or clear the message that is sent when a ticket is closed. Tags \`{username}\`, \`{userid}\` and
\`{usermention}\` can be used.

- Usage: `[text]`
- Alias: goodbyemessage, closemessage

## loggingplus

Set advanced logging which includes messages sent and received, to disabled, enabled with AI
summary, or enabled without AI summary. Cycles between them if no mode is specified.

- Usage: `[disabled|ai|plain]`
- Alias: advancedlogging, advancedlogs

## anonymous

Toggle default anonymous messages.

- Usage: `[enabled]`

## toggle

Toggle whether tickets can be created, optionally with reason if disabling.

- Usage: `[reason]`
- Alias: enable, disable

## aiprompt

Set or clear the additional AI prompt used by the \`aireply\` command.

- Usage: `[text]`

## panel

Send a message with a button that members can use to create a ticket, optionally with a custom
message.

- Usage: `[message]`
- Alias: ticketpanel

## viewconfig

View the configurations for the current server.

# Core

## reply

Reply to the ticket, useful when anonymous messaging is enabled.

- Usage: `<message>`
- Alias: r

## areply

Reply to the ticket anonymously.

- Usage: `<message>`
- Alias: ar

## aireply

Use AI to generate a response based on the context and the prompt, with optional additional
instructions. This command will prompt for confirmation.

- Usage: `[instructions]`
- Alias: air

## close

Close the channel.

- Usage: `[reason]`
- Alias: c

## aclose

Close the channel anonymously.

- Usage: `[reason]`
- Alias: ac

## silentclose

Close the channel without notifying the user. The closing message and the reason are not sent to the
user, but the ticket is still logged.

- Usage: `[reason]`

## closeall

Close all of the channels. Use `anonymous` to close them anonymously, or `silent` to close them
without notifying the users.

- Usage: `[silent|anonymous] [reason]`
- Alias: acloseall (same as `closeall anonymous`)

## blacklist

Blacklist a user or role to prevent them from creating tickets. If nothing is provided, this will
blacklist the user of the current ticket.

- Usage: `[users or roles]`
- Alias: block

## whitelist

Whitelist a user or role to allow them to create tickets. If nothing is provided, this will
whitelist the user of the current ticket.

- Usage: `[users or roles]`
- Alias: unblock

## blacklistclear

Remove all users or all roles from the blacklist.

- Usage: `<users|roles>`

## viewblacklist

View the blacklist.

# Direct Message

## new

Send message to another server, useful when confirmation messages are disabled.

- Usage: `<message>`
- Alias: create, switch, change

## send

Shortcut to send message to a server.

- Usage: `<server ID> <message>`

## confirmation

Enable or disable the confirmation message.

# General

## help

Shows the help menu or information for a specific command when specified.

- Usage: `[command]`
- Alias: h, commands

## ping

Pong! Get my latency.

## stats

See some super cool statistics about me.

- Alias: statistics, info

## partners

See the amazing stuff we have partnered with.

## invite

Get a link to invite me.

## support

Get a link to my support server.

- Alias: server

## website

Get the link to ModMail's website.

## source

Get the link to ModMail's GitHub repository.

- Alias: github

# Miscellaneous

## permissions

Show a member's permission in a channel when specified.

- Usage: `[member] [channel]`
- Alias: perms

## userinfo

Show some information about yourself or the member specified.

- Usage: `[member]`
- Alias: memberinfo

## serverinfo

Get some information about this server.

- Alias: guildinfo

# Premium

## premium info

Get some information about ModMail premium.

- Prefix command: premium
- Alias: donate, patron

## premium status

Get the premium status of this server.

- Prefix command: premiumstatus

## premium view

Get a list of servers you assigned premium to.

- Prefix command: viewpremium
- Alias: premiumlist

## premium assign

Assign premium slot to a server.

- Usage: `[server ID]`
- Prefix command: premiumassign

## premium remove

Remove premium slot from a server.

- Usage: `[server ID]`
- Prefix command: premiumremove

# Snippet

## snippet

Use a snippet.

- Usage: `<name>`
- Alias: s

## asnippet

Use a snippet anonymously.

- Usage: `<name>`
- Alias: as

## snippetadd

Add a snippet. Tags \`{username}\`, \`{userid}\` and \`{usermention}\` can be used.

- Usage: `<name> <content>`

## snippetedit

Edit the content of a snippet.

- Usage: `<name> <content>`

## snippetremove

Remove a snippet.

- Usage: `<name>`

## snippetclear

Remove all the snippets.

## viewsnippet

View all the snippets or a specific one if specified.

- Usage: `[name]`
- Alias: viewsnippets, snippetlist, vs
