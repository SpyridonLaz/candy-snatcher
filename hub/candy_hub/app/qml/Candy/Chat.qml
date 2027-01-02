import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T

// The chat beside the library. An agent, Claude or Gemini, answers here and shows what it finds in the window.
Rectangle {
    id: panel
    readonly property var now: chat.state
    readonly property bool ready: now.on && now.installed
    readonly property bool typing: field.activeFocus
    readonly property alias foot: composer.height    // what the field at the bottom takes
    property real covered: 0         // by a question above the field
    signal closed()
    signal itemWanted(int itemId)
    signal voiceSetupWanted()
    // before an agent is turned on: how it works, where the words go, and how to get it
    readonly property var about: ({
        claude: {
            how: "It uses Claude Code on this PC, the way you are signed in there: on a Claude plan it counts toward your plan.",
            goes: "What you write goes to Anthropic, with your account and its email address, and may be kept and reviewed there.",
            page: "https://code.claude.com/docs/en/setup"
        },
        gemini: {
            how: "It uses Antigravity (agy) on this PC, the way you are signed in there, and counts toward your Google plan.",
            goes: "What you write goes to Google, with your account. People at Google may read it, and it may be used to improve Google's products.",
            off: " To turn that use off, type agy in a terminal, then /config, and switch off Enable Telemetry.",
            page: "https://antigravity.google/docs/install/?tab=cli"
        }
    })[now.agent]
    readonly property bool speaking: voice.state.phase === "speaking"
    function talk() {
        if (voice.state.on) voice.stop()
        else if (voice.files.found) voice.start()
        else voiceSetupWanted()
    }
    function open() { visible = true; chat.opened(); focusField() }
    function close() { visible = false; closed() }
    function focusField() { if (ready) field.forceActiveFocus(); else panel.forceActiveFocus() }
    function send(words) {
        if (now.busy || !words.trim()) return false
        if (words.length > chat.longest) { chat.said("That is too long for one message."); return false }
        chat.send(words)
        list.follow = true
        return true
    }
    visible: false
    color: Theme.back
    Connections { target: chat; function onReturned(words) { field.text = field.text ? `${words}\n${field.text}` : words; field.cursorPosition = field.length } }
    onReadyChanged: if (!ready) voice.stop(); else if (visible) focusField()
    onVisibleChanged: if (!visible) voice.stop()     // no open microphone without its sign
    Keys.onEscapePressed: close()
    MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; hoverEnabled: true; onWheel: (wheel) => wheel.accepted = true }   // nothing behind it gets the click
    Rectangle { anchors { left: parent.left; top: parent.top; bottom: parent.bottom } width: 1; color: Theme.line }

    RowLayout {
        id: header
        anchors { left: parent.left; right: parent.right; top: parent.top; topMargin: Theme.xl; leftMargin: Theme.l; rightMargin: Theme.s }
        height: Theme.control
        spacing: Theme.xs
        T.AbstractButton {
            id: picker
            implicitHeight: Theme.control
            implicitWidth: contentItem.implicitWidth + 2 * Theme.s
            Layout.leftMargin: -Theme.s
            hoverEnabled: true
            focusPolicy: Qt.TabFocus
            Accessible.name: `Talking to ${panel.now.name}. Choose another agent`
            onClicked: agents.open()
            contentItem: Row {
                leftPadding: Theme.s
                spacing: Theme.s
                Text { text: Theme.caps(panel.now.name); font: Theme.display(Theme.large); color: Theme.text; anchors.verticalCenter: parent.verticalCenter }
                Text { text: "\ue70d"; font.family: Theme.icons; font.pixelSize: 12; color: picker.hovered ? Theme.text : Theme.soft; anchors.verticalCenter: parent.verticalCenter }
            }
            background: Rectangle { radius: Theme.round; color: picker.hovered ? Theme.hover : "transparent"; border.width: picker.visualFocus ? 2 : 0; border.color: Theme.mainLine }
            HoverHandler { cursorShape: Qt.PointingHandCursor }
            Tip { visible: picker.hovered && !agents.visible; text: "Talk to another agent. This starts a new chat." }
            CandyMenu {
                id: agents
                y: parent.height + Theme.xs
                Repeater {
                    model: panel.now.agents
                    Choice {
                        required property var modelData
                        text: modelData.on ? modelData.name : `${modelData.name}, not turned on`
                        checkable: true; checked: modelData.key === panel.now.agent
                        onTriggered: { chat.choose(modelData.key); panel.focusField() }
                    }
                }
            }
        }
        Item { Layout.fillWidth: true }
        IconButton { visible: chat.count > 0; glyph: "\ue710"; text: "New chat"; onClicked: { chat.fresh(); panel.focusField() } }
        IconButton { glyph: "\ue711"; text: "Close the chat"; keys: "Ctrl+J"; onClicked: panel.close() }
    }

    // before the first use
    ColumnLayout {
        visible: !panel.ready
        anchors { left: parent.left; right: parent.right; top: header.bottom; margins: Theme.l }
        spacing: Theme.m
        Label {
            Layout.fillWidth: true
            visible: !panel.now.installed
            text: `${panel.now.program} is not on this PC. Install it, sign in there, and try again.`
        }
        Press { visible: !panel.now.installed; text: "How to install it"; onClicked: hub.openLink(panel.about.page) }
        Press { visible: !panel.now.installed; text: "Try again"; quiet: true; onClicked: chat.opened() }
        Label { Layout.fillWidth: true; visible: panel.now.installed; strong: true; text: `Talk to ${panel.now.name} about your library` }
        Label {
            Layout.fillWidth: true
            visible: panel.now.installed
            text: `It finds and shows videos, puts them in lists, looks after your downloads, and tells you why something failed. ${panel.about.how}`
        }
        Label {
            Layout.fillWidth: true
            visible: panel.now.installed
            soft: true
            text: `${panel.about.goes} The same holds for the titles, creators, sites, dates, lists and download problems ${panel.now.name} looks up, and a page's link when it needs one.${panel.about.off ?? ""} `
                + "Your videos, pictures, logins and folders never do.\n\nSkipping, adding links you did not type, and more than 10 changes an hour wait for your Allow."
        }
        Press { visible: panel.now.installed; text: "Turn on"; main: true; onClicked: chat.turnOn(panel.now.agent) }
    }

    ListView {
        id: list
        property bool follow: true       // stays at the end while new words come
        anchors { left: parent.left; right: parent.right; top: header.bottom; bottom: composer.top; topMargin: Theme.m; leftMargin: Theme.l; rightMargin: Theme.xs; bottomMargin: Theme.s + panel.covered }
        visible: panel.ready
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        cacheBuffer: 4000
        T.ScrollBar.vertical: Scroll { id: bar }
        model: chat
        onContentHeightChanged: if (follow) Qt.callLater(positionViewAtEnd)
        onHeightChanged: if (follow) Qt.callLater(positionViewAtEnd)
        onMovementEnded: follow = atYEnd
        Connections { target: bar; function onPressedChanged() { if (!bar.pressed) list.follow = list.atYEnd } }
        WheelHandler { blocking: false; onWheel: { list.follow = false; settle.restart() } }   // the list itself scrolls
        Timer { id: settle; interval: 200; onTriggered: list.follow = list.atYEnd }
        delegate: ChatMessage { width: list.width - Theme.m; onItemWanted: (itemId) => panel.itemWanted(itemId) }
        footer: Item {
            width: list.width
            height: working.visible ? working.height + Theme.m : 0
            Label { id: working; visible: panel.now.busy && !panel.now.writing; text: `${panel.now.name} is working…`; soft: true }
        }
    }
    ColumnLayout {
        visible: panel.ready && chat.count === 0
        anchors { left: parent.left; right: parent.right; bottom: composer.top; margins: Theme.l }
        spacing: Theme.s
        Label { Layout.fillWidth: true; soft: true; text: "For example:" }
        Repeater {
            model: ["Show me something I saved long ago", "Why did my downloads fail?", "What do I save the most?"]
            Press { required property string modelData; text: modelData; onClicked: panel.send(modelData) }
        }
    }

    Item {
        id: composer
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: Theme.l; topMargin: 0 }
        visible: panel.ready
        height: visible ? box.height + (sign.visible ? sign.height + Theme.s : 0) : 0
        VoiceBar { id: sign; width: parent.width }
        Rectangle {
            id: box
            anchors.bottom: parent.bottom
            width: parent.width
            height: Math.max(Theme.control, Math.min(field.implicitHeight, 140))
            radius: Theme.round
            color: Theme.raised
            border.width: field.activeFocus ? 2 : 1
            border.color: field.activeFocus ? Theme.mainLine : Theme.line
            Flickable {
                id: page
                anchors { left: parent.left; right: speak.visible ? speak.left : act.left; top: parent.top; bottom: parent.bottom }
                clip: true
                contentHeight: field.height
                boundsBehavior: Flickable.StopAtBounds
                T.ScrollBar.vertical: Scroll {}
                T.TextArea {
                    id: field
                    width: page.width
                    height: Math.max(implicitHeight, page.height)
                    implicitHeight: contentHeight + topPadding + bottomPadding
                    leftPadding: Theme.m; rightPadding: Theme.s; topPadding: 8; bottomPadding: 8
                    wrapMode: TextEdit.Wrap
                    textFormat: TextEdit.PlainText
                    selectByMouse: true
                    font.family: Theme.body; font.pixelSize: Theme.normal
                    color: Theme.text
                    selectionColor: Theme.main; selectedTextColor: Theme.mainInk
                    Accessible.name: `Message to ${panel.now.name}`
                    onCursorRectangleChanged: {
                        const r = cursorRectangle
                        if (r.y < page.contentY) page.contentY = Math.max(0, r.y - topPadding)
                        else if (r.y + r.height > page.contentY + page.height) page.contentY = r.y + r.height + bottomPadding - page.height
                    }
                    Keys.onPressed: (event) => {
                        if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && !(event.modifiers & Qt.ShiftModifier)) {
                            event.accepted = true
                            if (panel.send(text)) clear()
                        } else if (event.key === Qt.Key_Escape) {
                            event.accepted = true
                            if (panel.now.busy) chat.stop(); else if (panel.speaking) voice.hush(); else panel.close()
                        }
                    }
                }
            }
            Label { x: Theme.m; y: 8; visible: !field.text && !field.preeditText; text: `Ask ${panel.now.name}`; soft: true }
            IconButton {
                id: speak
                anchors { right: act.left; bottom: parent.bottom; bottomMargin: 3 }
                side: Theme.control - 6
                visible: !voice.state.on
                glyph: "\ue720"
                text: voice.files.found ? `Talk with ${panel.now.name}` : `Talk with ${panel.now.name}: set it up first`
                keys: "Ctrl+M"
                onClicked: panel.talk()
            }
            IconButton {
                id: act
                anchors { right: parent.right; bottom: parent.bottom; margins: 3 }
                side: Theme.control - 6
                main: !panel.now.busy && field.text.trim() !== ""
                enabled: panel.now.busy || field.text.trim() !== ""
                glyph: panel.now.busy ? "\ue71a" : "\ue724"
                text: panel.now.busy ? "Stop" : "Send"
                keys: panel.now.busy ? "Esc" : "Enter"
                onClicked: {
                    if (panel.now.busy) chat.stop()
                    else if (panel.send(field.text)) field.clear()
                    field.forceActiveFocus()
                }
            }
        }
    }
}
