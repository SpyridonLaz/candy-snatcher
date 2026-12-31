import QtQuick
import QtQuick.Layouts

// One item that is waiting, failed, or can't be saved yet.
Item {
    id: line
    required property int index
    required property int itemId
    required property string title
    required property string problem
    required property string link
    required property real nextTry
    property bool again: false       // offers another try
    function why() {
        if (!problem) return ""
        const reason = /[.!?]$/.test(problem) ? problem : `${problem}.`
        if (again) return reason
        return nextTry * 1000 > Date.now() ? `${reason} Next try ${Theme.when(nextTry)}.` : `${reason} It is tried again after the others.`
    }
    implicitHeight: inside.implicitHeight + 2 * Theme.s
    Rectangle { anchors { fill: parent; leftMargin: -Theme.s; rightMargin: -Theme.s } radius: Theme.round; color: Theme.raised; opacity: over.hovered ? 1 : 0 }
    HoverHandler { id: over }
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
        IconButton { glyph: "\ue774"; text: "Open the original"; onClicked: hub.openLink(line.link) }
    }
}
