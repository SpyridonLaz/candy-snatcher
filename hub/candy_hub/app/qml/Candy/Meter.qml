import QtQuick

// Progress. share: 0 to 1, or -1 when it is not known how far.
Rectangle {
    id: meter
    property real share: 0
    implicitHeight: 6
    radius: height / 2
    color: Theme.line
    clip: true
    Accessible.role: Accessible.ProgressBar
    Accessible.name: share < 0 ? "Working" : `${Math.round(share * 100)} percent`
    Rectangle {
        id: fill
        height: parent.height; radius: parent.radius; color: Theme.mainLine
        width: meter.share < 0 ? parent.width * 0.3 : Math.max(meter.share > 0 ? height : 0, parent.width * Math.min(1, meter.share))
        x: 0
        Behavior on width { enabled: meter.share >= 0; NumberAnimation { duration: Theme.slow } }
        SequentialAnimation on x {
            running: meter.share < 0 && meter.visible && !calm
            loops: Animation.Infinite
            onStopped: fill.x = 0
            NumberAnimation { from: -meter.width * 0.3; to: meter.width; duration: 1200; easing.type: Easing.InOutQuad }
        }
    }
}
