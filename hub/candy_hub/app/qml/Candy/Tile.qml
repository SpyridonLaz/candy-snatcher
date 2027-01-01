import QtQuick
import QtMultimedia

// One video in the wall. Point at it for a silent preview.
Item {
    id: tile
    required property int index
    required property int itemId
    required property string title
    required property string creator
    required property real duration
    required property url source
    required property var filed
    required property var pictures   // of a post; empty for a video
    property bool current: false     // chosen with the keyboard
    property bool still: false       // no previews right now
    signal opened()
    signal menuWanted()
    Accessible.role: Accessible.Button
    Accessible.name: `${title}, ${creator}, ${pictures.length ? pictures.length === 1 ? "1 picture" : `${pictures.length} pictures` : Theme.clock(duration)}`
    Accessible.onPressAction: opened()

    Rectangle {
        id: frame
        anchors { fill: parent; margins: 5 }
        radius: Theme.round
        color: Theme.raised
        clip: true

        Text {
            anchors.centerIn: parent
            visible: picture.status !== Image.Ready
            text: tile.pictures.length ? "\ue91b" : "\ue714"; font.family: Theme.icons; font.pixelSize: 28; color: Theme.soft
        }
        Image {
            id: picture
            anchors.fill: parent
            source: `image://pictures/${tile.itemId}`
            sourceSize.width: 480
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            opacity: status === Image.Ready ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.slow } }
        }
        Loader {
            anchors.fill: parent
            active: preview.ready && pointer.hovered && !tile.still && !tile.pictures.length
            sourceComponent: VideoOutput {
                id: moving
                fillMode: VideoOutput.PreserveAspectCrop
                opacity: film.position > 0 ? 1 : 0
                MediaPlayer { id: film; source: tile.source; videoOutput: moving; loops: MediaPlayer.Infinite; Component.onCompleted: play() }
            }
        }
        Rectangle {
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: words.height + 56
            gradient: Gradient {
                GradientStop { position: 0; color: "transparent" }
                GradientStop { position: 0.55; color: "#99000000" }
                GradientStop { position: 1; color: "#e6000000" }
            }
        }
        Column {
            id: words
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: Theme.m }
            spacing: 2
            Label {
                width: parent.width; text: tile.title; strong: true; color: Theme.glassInk; font.pixelSize: 13
                maximumLineCount: 2; elide: Text.ElideRight
            }
            CreatorName { width: parent.width; itemId: tile.itemId; text: tile.creator; color: Theme.glassSoft; font.pixelSize: Theme.small }
        }
        Text {
            anchors { right: parent.right; top: parent.top; margins: Theme.s }
            text: tile.duration ? Theme.clock(tile.duration) : ""
            font.family: Theme.head; font.pixelSize: 13; color: Theme.glassInk
            style: Text.Outline; styleColor: "#99000000"
        }
        Row {   // how many pictures
            visible: tile.pictures.length > 0
            anchors { right: parent.right; top: parent.top; margins: Theme.s }
            spacing: 4
            component Mark: Text { color: Theme.glassInk; font.pixelSize: 13; style: Text.Outline; styleColor: "#99000000"; anchors.verticalCenter: parent.verticalCenter }
            Mark { text: "\ue91b"; font.family: Theme.icons }
            Mark { visible: tile.pictures.length > 1; text: tile.pictures.length; font.family: Theme.head }
        }
        Row {   // the candies of its collections
            anchors { left: parent.left; top: parent.top; margins: Theme.s }
            spacing: 3
            Repeater {
                model: tile.filed
                Rectangle { required property int modelData; width: 14; height: 14; radius: 5; color: Theme.candy(modelData); border.color: "#66000000" }
            }
        }
    }
    // Rounded corners: clip only cuts straight, so the corners are painted over.
    Canvas {
        id: corners
        anchors.fill: frame
        property color back: Theme.back
        onBackChanged: requestPaint()
        onPaint: {
            const c = getContext("2d"), r = Theme.round, w = width, h = height
            c.reset(); c.fillStyle = back
            for (const [x, y, sx, sy] of [[0, 0, 1, 1], [w, 0, -1, 1], [0, h, 1, -1], [w, h, -1, -1]]) {
                c.beginPath(); c.moveTo(x, y); c.lineTo(x + sx * r, y)
                c.quadraticCurveTo(x, y, x, y + sy * r); c.closePath(); c.fill()
            }
        }
    }
    Rectangle {
        anchors { fill: parent; margins: 2 }
        radius: Theme.round + 3
        color: "transparent"
        visible: pointer.hovered || tile.current
        border.width: 3
        border.color: tile.current ? Theme.mainLine : Theme.soft
    }
    Timer { id: preview; property bool ready: false; interval: 450; running: pointer.hovered && !tile.still; onTriggered: ready = true }
    HoverHandler { id: pointer; cursorShape: Qt.PointingHandCursor; onHoveredChanged: if (!hovered) preview.ready = false }
    TapHandler { onTapped: tile.opened() }
    TapHandler { acceptedButtons: Qt.RightButton; onTapped: tile.menuWanted() }
}
