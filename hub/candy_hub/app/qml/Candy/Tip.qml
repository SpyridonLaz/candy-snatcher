import QtQuick
import QtQuick.Templates as T

T.ToolTip {
    id: tip
    delay: 500
    y: -height - Theme.s
    x: parent ? (parent.width - width) / 2 : 0
    margins: Theme.xs
    padding: Theme.s
    topPadding: 6; bottomPadding: 6
    implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
    implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding
    closePolicy: T.Popup.NoAutoClose
    contentItem: Label { text: tip.text; font.pixelSize: Theme.small; wrapMode: Text.NoWrap }
    background: Rectangle { radius: Theme.round; color: Theme.raised; border.color: Theme.line }
}
