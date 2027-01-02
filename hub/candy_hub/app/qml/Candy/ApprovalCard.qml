import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T

// An agent wants to do something: what exactly, on what, and your answer. Shows the oldest question first.
Rectangle {
    id: card
    readonly property var waiting: hub.state.agents.requests
    readonly property var now: waiting.length ? waiting[0] : null
    readonly property string asked: now ? now.id : ""
    // A click meant for what was here before must not answer: the question has to be in sight for a moment first.
    readonly property bool inSight: Window.active && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property bool ready: false
    function settleAgain() { ready = false; if (asked && inSight) settle.restart(); else settle.stop() }
    onAskedChanged: { lines.positionViewAtBeginning(); settleAgain() }
    onInSightChanged: settleAgain()
    onXChanged: settleAgain()
    onYChanged: settleAgain()
    function answer(allow) { no.focus = false; yes.focus = false; hub.answerAgent(asked, allow) }   // the next question needs its own click
    Timer { id: settle; interval: 800; onTriggered: card.ready = true }

    visible: now !== null
    width: 400
    height: inside.implicitHeight + 2 * Theme.l
    radius: Theme.round
    color: Theme.raised
    border.width: 2; border.color: Theme.mainLine
    Accessible.role: Accessible.AlertMessage
    Accessible.name: now ? `${now.agent} asks: ${now.title}` : ""
    MouseArea { anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.AllButtons; onWheel: (wheel) => wheel.accepted = true }   // nothing behind it gets the click

    ColumnLayout {
        id: inside
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: Theme.l }
        spacing: Theme.m
        Label { Layout.fillWidth: true; text: card.now ? `${card.now.agent} asks` : ""; soft: true }
        Label { Layout.fillWidth: true; text: card.now ? `${card.now.title}?` : ""; strong: true; font.pixelSize: Theme.big }
        ListView {
            id: lines
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(contentHeight, 180)
            clip: true
            spacing: Theme.xs
            boundsBehavior: Flickable.StopAtBounds
            model: card.now ? card.now.lines : []
            T.ScrollBar.vertical: Scroll {}
            delegate: Label { required property string modelData; width: lines.width - Theme.l; text: modelData; wrapMode: Text.WrapAtWordBoundaryOrAnywhere }
        }
        RowLayout {
            spacing: Theme.s
            Label { Layout.fillWidth: true; soft: true; text: card.waiting.length > 1 ? `${card.waiting.length - 1} more after this` : "" }
            Press { id: no; text: "No"; enabled: card.ready; onClicked: card.answer(false) }
            Press { id: yes; text: "Allow"; main: true; enabled: card.ready; onClicked: card.answer(true) }
        }
    }
}
