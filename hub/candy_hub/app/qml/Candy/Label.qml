import QtQuick

// Always plain text: titles come from the internet.
Text {
    property bool soft: false
    property bool strong: false
    textFormat: Text.PlainText
    color: soft ? Theme.soft : Theme.text
    font.family: Theme.body
    font.pixelSize: Theme.normal
    font.weight: strong ? Font.DemiBold : Font.Normal
    wrapMode: Text.Wrap
}
