import QtQuick
import QtQuick.Layouts

// What is being downloaded, with pause always in reach.
Rectangle {
    id: panel
    signal opened()
    readonly property var now: hub.state
    readonly property bool busy: now.current.id !== undefined
    readonly property int remaining: now.counts.queued + now.counts.downloading
    visible: remaining > 0 || busy
    implicitHeight: visible ? inside.implicitHeight + 2 * Theme.m : 0
    color: "transparent"
    Rectangle { width: parent.width; height: 1; color: Theme.line }

    TapHandler { onTapped: panel.opened() }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    ColumnLayout {
        id: inside
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: Theme.m }
        spacing: Theme.xs
        RowLayout {
            Label {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignBaseline
                text: panel.busy ? (panel.now.paused ? "Saving the last one" : "Saving") : panel.now.paused ? "Paused" : "Waiting"
                strong: true
            }
            Text { text: `${panel.remaining} left`; font.family: Theme.head; font.pixelSize: Theme.normal; color: Theme.soft; Layout.alignment: Qt.AlignBaseline }
            IconButton {
                side: 30
                glyph: panel.now.paused ? "\ue768" : "\ue769"
                text: panel.now.paused ? "Resume downloads" : "Pause downloads"
                onClicked: hub.setPaused(!panel.now.paused)
            }
        }
        Label {
            Layout.fillWidth: true
            visible: !panel.now.paused || panel.busy
            text: panel.busy ? panel.now.current.title || "Untitled video" : panel.now.waiting.text || "The next one starts soon."
            soft: true; font.pixelSize: Theme.small
            elide: Text.ElideRight; maximumLineCount: panel.busy ? 1 : 3
        }
        Meter {
            Layout.fillWidth: true
            Layout.topMargin: Theme.xs
            visible: panel.busy
            share: panel.now.current.percent === undefined || panel.now.current.percent === null ? -1 : panel.now.current.percent / 100
        }
    }
}
