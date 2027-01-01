import QtQuick
import QtQuick.Layouts

// One item that is waiting, failed, skipped, or can't be saved yet. Right click or the three dots for more.
Item {
    id: line
    required property int index
    required property int itemId
    required property string title
    required property string problem
    required property string link
    required property real nextTry
    property string list: "queued"   // queued, failed, unsupported or skipped
    property bool again: list === "failed"   // offers another try
    signal menuWanted()
    function why() {
        if (!problem) return ""
        const reason = /[.!?]$/.test(problem) ? problem : `${problem}.`
        if (again || list !== "queued") return reason
        return nextTry * 1000 > Date.now() ? `${reason} Next try ${Theme.when(nextTry)}.` : `${reason} It is tried again after the others.`
    }
    implicitHeight: inside.implicitHeight + 2 * Theme.s
    Rectangle { anchors { fill: parent; leftMargin: -Theme.s; rightMargin: -Theme.s } radius: Theme.round; color: Theme.raised; opacity: over.hovered ? 1 : 0 }
    Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.line }
    HoverHandler { id: over }
    TapHandler { acceptedButtons: Qt.RightButton; onTapped: line.menuWanted() }
    RowLayout {
        id: inside
        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter }
        spacing: Theme.m
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 1
            Label { Layout.fillWidth: true; text: line.title; maximumLineCount: 1; elide: Text.ElideRight }
            Label {
                Layout.fillWidth: true
                visible: text !== ""
                text: line.why()
                color: line.again ? Theme.bad : Theme.soft; font.pixelSize: Theme.small
            }
        }
        Press { visible: line.again; text: "Try again"; onClicked: hub.retry(line.itemId) }
        Press { visible: line.list === "skipped"; text: "Bring back"; onClicked: hub.bringBack(line.itemId) }
        IconButton { glyph: "\ue774"; text: "Open the original"; onClicked: hub.openLink(line.link) }
        IconButton { glyph: "\ue712"; text: "More"; onClicked: line.menuWanted() }
    }
}
