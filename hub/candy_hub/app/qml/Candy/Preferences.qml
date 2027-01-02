import QtQuick
import QtQuick.Dialogs
import QtQuick.Layouts
import QtQuick.Templates as T

Item {
    id: page
    readonly property var now: hub.state
    property string code: ""
    property int secondsLeft: 0
    property int clientsBefore: 0
    property string agentHow: ""     // what to do with the setup that was just copied

    onVisibleChanged: if (visible) { hub.checkTools(); voice.check() } else { code = ""; agentHow = ""; agents.adding = false }
    onNowChanged: if (code && now.clients.length > clientsBefore) { code = ""; hub.said("The browser is paired", false) }
    Timer {
        interval: 1000; repeat: true; running: page.code !== ""
        onTriggered: if (--page.secondsLeft <= 0) page.code = ""
    }
    function showPrograms() { scrollTo(programs) }
    function showVoice() { scrollTo(talking) }
    function scrollTo(section) {
        Qt.callLater(() => scroller.contentY = Math.max(0, Math.min(all.y + section.y - Theme.m, scroller.contentHeight - scroller.height)))
    }
    FolderDialog { id: chooser; title: "Where should your videos go?"; onAccepted: hub.setArchive(selectedFolder) }

    Flickable {
        id: scroller
        anchors.fill: parent
        contentHeight: all.implicitHeight + 2 * Theme.xl
        boundsBehavior: Flickable.StopAtBounds
        T.ScrollBar.vertical: Scroll {}
        ColumnLayout {
            id: all
            x: Theme.xl; y: Theme.xl
            width: Math.min(760, scroller.width - 2 * Theme.xl)
            spacing: Theme.m
            Text { text: "SETTINGS"; Accessible.name: "Settings"; font: Theme.display(Theme.title); color: Theme.text; Layout.preferredHeight: Theme.control }

            Section {
                title: "Video folder"
                note: page.now.archive ? `${page.now.archive}\n${page.now.free} GB free` : "Not chosen yet. Nothing is downloaded before that."
                Press { visible: page.now.archive !== ""; text: "Open"; onClicked: hub.openArchive() }
                Press { text: page.now.archive ? "Change" : "Choose"; main: !page.now.archive; onClicked: chooser.open() }
            }
            Section {
                title: "Browser extension"
                note: page.now.clients.length ? "Snatches the video you are looking at, and finds what you save on Facebook." : "Not installed yet. It takes a minute, once for every browser."
                Press {
                    text: "Connect a browser"
                    main: false
                    onClicked: { const made = hub.newCode(); page.clientsBefore = page.now.clients.length; page.code = made.code; page.secondsLeft = made.seconds }
                }
                below: [
                    ColumnLayout {
                        id: steps
                        property bool open: !page.now.clients.length
                        Layout.fillWidth: true
                        spacing: Theme.m
                        Press { visible: !steps.open; text: "Add it to another browser"; onClicked: steps.open = true }
                        component Step: RowLayout {
                            property int number
                            property string words
                            default property alias action: end.data
                            visible: steps.open
                            Layout.fillWidth: true
                            spacing: Theme.m
                            Rectangle { width: 26; height: 26; radius: Theme.round; color: Theme.fill; Text { anchors.centerIn: parent; text: number; font.family: Theme.head; font.pixelSize: Theme.normal; color: Theme.text } }
                            Label { Layout.fillWidth: true; text: words }
                            RowLayout { id: end; spacing: Theme.s }
                        }
                        Step {
                            number: 1; words: "Open the extensions page. Copy its address and paste it in the address bar."
                            Press { text: "Chrome"; onClicked: hub.copyText("chrome://extensions", "Paste it in Chrome's address bar") }
                            Press { text: "Edge"; onClicked: hub.copyText("edge://extensions", "Paste it in Edge's address bar") }
                        }
                        Step { number: 2; words: "Turn on Developer mode, then press Load unpacked." }
                        Step {
                            number: 3; words: "Paste the folder's path in the window that opens, and choose that folder."
                            Press { glyph: "\ue8c8"; text: "Copy path"; main: !page.now.clients.length; onClicked: hub.copyText(hub.extensionFolder, "Path copied") }
                            IconButton { glyph: "\ue8b7"; text: "Show the folder"; onClicked: hub.openExtensionFolder() }
                        }
                        Step { number: 4; words: "Pin the candy icon in the browser, press Connect a browser here, and type the code there." }
                    },
                    Rectangle {
                        visible: page.code !== ""
                        Layout.fillWidth: true
                        implicitHeight: codeRow.implicitHeight + 2 * Theme.l
                        radius: Theme.round; color: Theme.raised
                        ColumnLayout {
                            id: codeRow
                            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: Theme.l }
                            Label { Layout.fillWidth: true; text: "Click the Candy Snatcher icon in your browser and type this code:" }
                            Text { text: page.code.replace(/(\d{3})(\d{3})/, "$1 $2"); font.family: Theme.head; font.pixelSize: Theme.code; font.letterSpacing: 4; color: Theme.mainLine }
                            Label { text: `Works once, for ${Theme.clock(page.secondsLeft)}`; soft: true }
                        }
                    },
                    Repeater {
                        model: page.now.clients
                        RowLayout {
                            required property var modelData
                            Label { Layout.fillWidth: true; text: `${parent.modelData.name}, ${parent.modelData.here ? "connected now" : "not open right now"}` }
                            Press { text: "Disconnect"; quiet: true; onClicked: hub.removeClient(parent.modelData.id) }
                        }
                    }
                ]
            }
            Section {
                id: agents
                property bool adding: false
                readonly property var all: page.now.agents
                title: "AI agents"
                note: "Lets an AI agent on this PC, such as Claude Code, search your library and run your downloads. None is connected until you do it here.\n"
                    + "It can read titles, creators, sites and download problems, and the link of a page when it asks for one. What it reads goes to the company behind it, which may keep and review it. "
                    + "It never gets your videos, pictures, logins or folders.\n"
                    + "Skipping, adding links, and more than 10 changes an hour wait for your Allow in this window."
                Press { visible: !agents.adding; text: "Connect an agent"; onClicked: { page.agentHow = ""; agents.adding = true } }
                below: [
                    Repeater {
                        model: chat.state.offered ? chat.state.agents.filter((one) => one.on) : []
                        RowLayout {
                            required property var modelData
                            Label { Layout.fillWidth: true; text: `${parent.modelData.name} in this window (Ctrl+J), turned on` }
                            Press { text: "Turn off"; quiet: true; Accessible.name: `Turn off ${parent.modelData.name}`; onClicked: chat.turnOff(parent.modelData.key) }
                        }
                    },
                    Flow {
                        visible: agents.adding
                        Layout.fillWidth: true
                        spacing: Theme.s
                        Repeater {
                            model: [["claude", "Claude Code"], ["codex", "Codex"], ["other", "Another agent"]]
                            Press { required property var modelData; glyph: "\ue8c8"; text: modelData[1]; onClicked: { page.agentHow = hub.connectAgent(modelData[0]); agents.adding = false } }
                        }
                        Press { text: "Cancel"; quiet: true; onClicked: agents.adding = false }
                    },
                    Label { visible: agents.adding; Layout.fillWidth: true; soft: true; text: "Choose yours. This copies its setup, with a key of its own." },
                    Label { visible: page.agentHow !== ""; Layout.fillWidth: true; text: `The setup is copied. ${page.agentHow} It holds a key, so don't share it.` },
                    Repeater {
                        model: agents.all.connected.length
                        RowLayout {
                            required property int index
                            readonly property var one: agents.all.connected[index] ?? ({})
                            Label { Layout.fillWidth: true; text: `${parent.one.name}, ${parent.one.used_at ? `last here ${Theme.when(parent.one.used_at)}` : "not used yet"}` }
                            Press { text: "Disconnect"; quiet: true; Accessible.name: `Disconnect ${parent.one.name}`; onClicked: hub.disconnectAgent(parent.one.id) }
                        }
                    },
                    Label { visible: agents.all.log.length > 0; text: "What agents did last"; strong: true; Layout.topMargin: Theme.s },
                    Repeater {
                        model: agents.all.log.length
                        Label {
                            required property int index
                            readonly property var one: agents.all.log[index] ?? ({})
                            readonly property string end: ({ asked: "asked you", allowed: "you allowed it", refused: "you said no", failed: "did not work" })[one.outcome] ?? ""
                            Layout.fillWidth: true
                            soft: true; font.pixelSize: Theme.small
                            text: `${Theme.when(one.at)}, ${one.agent}: ${one.what}${end ? ` (${end})` : ""}`
                        }
                    }
                ]
            }
            Section {
                id: talking
                readonly property var one: voice.files
                readonly property bool missing: one.checked && !one.found
                visible: chat.state.offered
                title: "Talk aloud in the chat"
                note: "A spoken conversation with the agent in the chat (Ctrl+M). Speak to interrupt. What you say is understood on this PC and goes to the agent as text; the sound is never saved or sent. "
                    + "The microphone is open only during a conversation, which ends by itself after two minutes of silence."
                Press { visible: talking.missing && !talking.one.installing; text: talking.one.problem ? "Try again" : `Install (${Theme.megabytes(talking.one.size)})`; onClicked: voice.install() }
                Press { visible: talking.one.installing && !talking.one.stopping; text: "Cancel"; quiet: true; onClicked: voice.cancel() }
                below: [
                    Label {
                        Layout.fillWidth: true
                        text: talking.one.stopping ? "Stopping…" : talking.one.installing ? `Installing, ${talking.one.percent}%` : talking.one.problem
                            || (!talking.one.checked ? "Checking…" : talking.missing ? "Not installed yet." : "Choose a voice. You hear it when you click.")
                        color: talking.one.problem && !talking.one.installing ? Theme.bad : Theme.text
                    },
                    Meter { Layout.fillWidth: true; visible: talking.one.installing; share: talking.one.percent / 100 },
                    Label {
                        Layout.fillWidth: true
                        visible: talking.missing
                        soft: true
                        text: "It comes from Hugging Face and takes about a gigabyte of memory while you talk. By installing it you accept the terms of the Supertonic voices: lawful use, and no harm to others."
                    },
                    Press { visible: talking.missing; text: "Read the terms"; quiet: true; onClicked: hub.openLink(voice.terms) },
                    Flow {
                        visible: talking.one.found !== ""
                        Layout.fillWidth: true
                        spacing: Theme.s
                        Repeater {
                            model: ["F1", "F3", "M1", "M3"]
                            Press {
                                required property int index
                                required property string modelData
                                readonly property bool chosen: voice.state.voice === modelData
                                glyph: chosen ? "\ue73e" : "\ue767"
                                text: `Voice ${index + 1}`
                                Accessible.name: chosen ? `${text}, chosen` : `Choose and hear ${text}`
                                onClicked: voice.choose(modelData)
                            }
                        }
                    }
                ]
            }
            Section {
                title: "Start with Windows"
                note: "Keeps saving in the background. The window stays closed until you open it."
                Toggle { text: "Start with Windows"; checked: page.now.autostart; onToggled: hub.setAutostart(checked) }
            }
            Section {
                id: programs
                title: "Needed programs"
                note: "Candy Snatcher downloads them from their makers and keeps them in its own folder."
                below: Repeater {
                    model: page.now.tools.length
                    ColumnLayout {
                        id: tool
                        required property int index
                        readonly property var one: page.now.tools[index]
                        Layout.fillWidth: true
                        Layout.topMargin: Theme.s
                        spacing: Theme.s
                        RowLayout {
                            spacing: Theme.l
                            ColumnLayout {
                                spacing: 2
                                Layout.fillWidth: true
                                Label { Layout.fillWidth: true; text: tool.one.name }
                                Label { Layout.fillWidth: true; text: tool.one.why; soft: true }
                                Label {
                                    Layout.fillWidth: true
                                    readonly property bool missing: tool.one.checked && !tool.one.found
                                    text: tool.one.stopping ? "Stopping…" : tool.one.installing ? `Installing, ${tool.one.percent}%` : tool.one.problem || (!tool.one.checked ? "Checking…" : missing ? "Not installed." : `Ready. ${tool.one.found}`)
                                    color: !tool.one.installing && (tool.one.problem || missing) ? Theme.bad : Theme.soft
                                }
                            }
                            Press {
                                visible: !tool.one.installing && tool.one.checked && !tool.one.found
                                text: tool.one.problem ? "Try again" : `Install (${Math.round(tool.one.size / 1e6)} MB)`
                                Accessible.name: `Install ${tool.one.name}`
                                onClicked: hub.installTool(tool.one.key)
                            }
                            Press { visible: tool.one.installing && !tool.one.stopping; text: "Cancel"; quiet: true; onClicked: hub.cancelTool(tool.one.key) }
                        }
                        Meter { Layout.fillWidth: true; visible: tool.one.installing; share: tool.one.percent / 100 }
                    }
                }
            }
            Section {
                title: "Backup"
                note: page.now.backup_reported ? `Bit Burrow last reported ${Theme.when(page.now.backup_reported)}.` : "Bit Burrow has not reported yet. To back up your videos, add the video folder as a source there."
            }
        }
    }
}
