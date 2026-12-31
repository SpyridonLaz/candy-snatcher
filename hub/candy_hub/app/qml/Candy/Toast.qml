import QtQuick

// A short message at the bottom that goes away by itself.
Rectangle {
    id: toast
    property bool bad: false
    function say(text, wrong) { words.text = text; bad = wrong; opacity = 1; away.interval = wrong ? 7000 : 2500; away.restart() }
    anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: Theme.xxl }
    width: Math.min(words.implicitWidth + 2 * Theme.l, parent.width - 2 * Theme.xl)
    height: words.height + 2 * Theme.m
    radius: Theme.round
    color: Theme.text
    opacity: 0
    visible: opacity > 0
    Behavior on opacity { NumberAnimation { duration: Theme.quick } }
    Accessible.role: Accessible.AlertMessage
    Accessible.name: words.text
    Label { id: words; anchors.centerIn: parent; width: Math.min(implicitWidth, toast.parent.width - 2 * Theme.xl - 2 * Theme.l); color: Theme.back; strong: toast.bad }
    Timer { id: away; onTriggered: toast.opacity = 0 }
    TapHandler { onTapped: toast.opacity = 0 }
}
