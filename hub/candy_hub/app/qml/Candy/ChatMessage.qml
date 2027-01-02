import QtQuick
import QtQuick.Layouts

// One thing said in the chat, or something the agent did. Always plain text, which can be selected and copied.
Item {
    id: message
    required property string who     // you, agent, did or problem
    required property string words
    required property var items      // saved items the answer names: {id, title}
    signal itemWanted(int itemId)
    readonly property bool you: who === "you"
    implicitHeight: inside.implicitHeight + (you ? 2 * Theme.s : 0) + (who === "did" ? Theme.xs : Theme.m)

    Rectangle { visible: message.you; anchors { fill: inside; margins: -Theme.s; leftMargin: -Theme.m; rightMargin: -Theme.m } radius: Theme.round; color: Theme.raised }
    ColumnLayout {
        id: inside
        x: message.you ? parent.width - width - Theme.m : 0
        y: message.you ? Theme.s : 0
        width: message.you ? Math.min(text.implicitWidth, parent.width - Theme.xxl - Theme.m) : parent.width
        spacing: Theme.s
        TextEdit {
            id: text
            Layout.fillWidth: true
            text: message.words
            textFormat: TextEdit.PlainText
            readOnly: true
            selectByMouse: true
            activeFocusOnPress: false
            wrapMode: TextEdit.Wrap
            font.family: Theme.body
            font.pixelSize: message.who === "did" ? Theme.small : Theme.normal
            color: message.who === "problem" ? Theme.bad : message.who === "did" ? Theme.soft : Theme.text
            selectionColor: Theme.main; selectedTextColor: Theme.mainInk
            Accessible.name: `${({ you: "You", agent: chat.state.name, did: "Done", problem: "Problem" })[message.who]}: ${message.words}`
        }
        Repeater {
            model: message.items.length
            Press {
                required property int index
                readonly property var one: message.items[index] ?? ({})
                Layout.fillWidth: true
                glyph: "\ue768"
                text: one.title ?? ""
                onClicked: message.itemWanted(one.id)
                contentItem: Item {
                    Text { id: sign; anchors.verticalCenter: parent.verticalCenter; text: "\ue768"; font.family: Theme.icons; font.pixelSize: 15; color: Theme.text }
                    Label { anchors { left: sign.right; leftMargin: Theme.s; right: parent.right; verticalCenter: parent.verticalCenter } text: parent.parent.text; wrapMode: Text.NoWrap; elide: Text.ElideRight }
                }
            }
        }
    }
}
