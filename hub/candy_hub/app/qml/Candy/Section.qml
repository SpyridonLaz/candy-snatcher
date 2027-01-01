import QtQuick
import QtQuick.Layouts

// One setting: what it is, how it stands, and its control on the right.
Rectangle {
    id: section
    property string title
    property string note
    property bool bad: false
    default property alias controls: side.data
    property alias below: under.data
    Layout.fillWidth: true
    implicitHeight: inside.implicitHeight + 2 * Theme.l
    color: "transparent"
    Rectangle { width: parent.width; height: 1; color: Theme.line }
    ColumnLayout {
        id: inside
        anchors { left: parent.left; right: parent.right; top: parent.top; topMargin: Theme.l }
        spacing: Theme.m
        RowLayout {
            spacing: Theme.l
            ColumnLayout {
                spacing: 2
                Layout.fillWidth: true
                Label { text: section.title; strong: true; Layout.fillWidth: true }
                Label { text: section.note; soft: !section.bad; color: section.bad ? Theme.bad : Theme.soft; visible: text !== ""; Layout.fillWidth: true; wrapMode: Text.WrapAtWordBoundaryOrAnywhere }
            }
            RowLayout { id: side; spacing: Theme.s; Layout.alignment: Qt.AlignVCenter }
        }
        ColumnLayout { id: under; spacing: Theme.s; Layout.fillWidth: true; visible: implicitHeight > 0 }
    }
}
