import QtQuick

// The sign that the microphone is open, what is going on, and the way out. In the chat, or over a full screen video.
Rectangle {
    id: sign
    property bool onVideo: false
    readonly property var now: voice.state
    readonly property string words: ({
        starting: "Getting ready…", listening: "Listening", hearing: "Hearing you", thinking: `${chat.state.name} is thinking`,
        speaking: `${chat.state.name} is speaking`, deaf: "Not listening while a video plays"
    })[now.phase] ?? ""
    visible: now.on
    implicitHeight: inside.implicitHeight + 2 * Theme.xs
    radius: Theme.round
    color: onVideo ? Theme.glass : Theme.raised
    Accessible.role: Accessible.StaticText
    Accessible.name: `Voice conversation: ${words}`

    Column {
        id: inside
        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter }
        Item {
            width: parent.width
            height: Theme.control
            Text {
                id: microphone
                x: Theme.m
                anchors.verticalCenter: parent.verticalCenter
                text: sign.now.phase === "deaf" ? "\uf781" : "\ue720"
                font.family: Theme.icons; font.pixelSize: 17
                color: sign.onVideo ? Theme.main : Theme.mainLine
            }
            Label {
                anchors { left: microphone.right; leftMargin: Theme.s; right: quiet.visible ? quiet.left : end.left; verticalCenter: parent.verticalCenter }
                text: sign.words
                color: sign.onVideo ? Theme.glassInk : Theme.text
                wrapMode: Text.NoWrap; elide: Text.ElideRight
            }
            IconButton {
                id: quiet
                anchors { right: end.left; verticalCenter: parent.verticalCenter }
                visible: sign.now.phase === "speaking"
                glyph: "\ue71a"; text: "Stop speaking"; onVideo: sign.onVideo
                onClicked: voice.hush()
            }
            IconButton {
                id: end
                anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                glyph: "\ue711"; text: "End the conversation"; keys: "Ctrl+M"; onVideo: sign.onVideo
                onClicked: voice.stop()
            }
        }
        Rectangle {                  // how loud the user is: the microphone works
            x: Theme.m; width: parent.width - 2 * Theme.m; height: 2
            color: sign.onVideo ? Theme.glassHover : Theme.line
            Rectangle { height: parent.height; width: parent.width * voice.level; color: sign.onVideo ? Theme.main : Theme.mainLine }
        }
        Label {
            visible: text !== ""
            x: Theme.m; width: parent.width - 2 * Theme.m; topPadding: Theme.s; bottomPadding: Theme.xs
            text: sign.now.hint
            color: sign.onVideo ? Theme.glassInk : Theme.bad
        }
    }
}
