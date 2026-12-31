import QtQuick

// Nothing to show: says why, and what to do about it.
Column {
    id: empty
    property string glyph
    property string title
    property string advice
    property string action
    signal acted()
    spacing: Theme.m
    width: Math.min(420, parent ? parent.width - 2 * Theme.xl : 420)
    anchors.centerIn: parent
    Text { anchors.horizontalCenter: parent.horizontalCenter; text: empty.glyph; font.family: Theme.icons; font.pixelSize: 44; color: Theme.soft }
    Text {
        width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap; textFormat: Text.PlainText
        text: empty.title; font.family: Theme.head; font.pixelSize: 22; color: Theme.text
    }
    Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: empty.advice; soft: true; visible: text !== "" }
    Press { anchors.horizontalCenter: parent.horizontalCenter; visible: empty.action !== ""; text: empty.action; main: true; onClicked: empty.acted() }
}
