"""Synthetic .NET RESX fixtures (no real product resources).

Covers the structures the RESX filter must handle: `<root>` + `<resheader>` blocks,
plain `<data>`/`<value>`/`<comment>` string resources, `xml:space="preserve"`,
composite-format placeholders (`{0}`, `{1,-10:N0}`, `{2:yyyy-MM-dd}`, escaped `{{`/`}}`),
typed/serialized/file-ref/MIME-base64 resources, duplicate keys, empty values, CRLF/BOM
variants, satellite (culture-named) files and malformed/adversarial payloads.

All payloads are fictional test data.
"""

from __future__ import annotations

UTF8_BOM = b"\xef\xbb\xbf"

_RESX_DECLARATION = '<?xml version="1.0" encoding="utf-8"?>\n'

_RESX_SCHEMA = """  <xsd:schema id="root" xmlns="" xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:msdata="urn:schemas-microsoft-com:xml-msdata">
    <xsd:import namespace="http://www.w3.org/XML/1998/namespace" />
    <xsd:element name="root" msdata:IsDataSet="true">
      <xsd:complexType>
        <xsd:choice maxOccurs="unbounded">
          <xsd:element name="metadata">
            <xsd:complexType>
              <xsd:sequence>
                <xsd:element name="value" type="xsd:string" minOccurs="0" />
              </xsd:sequence>
              <xsd:attribute name="name" use="required" type="xsd:string" />
              <xsd:attribute name="type" type="xsd:string" />
              <xsd:attribute name="mimetype" type="xsd:string" />
              <xsd:attribute ref="xml:space" />
            </xsd:complexType>
          </xsd:element>
          <xsd:element name="assembly">
            <xsd:complexType>
              <xsd:attribute name="alias" type="xsd:string" />
              <xsd:attribute name="name" type="xsd:string" />
            </xsd:complexType>
          </xsd:element>
          <xsd:element name="data">
            <xsd:complexType>
              <xsd:sequence>
                <xsd:element name="value" type="xsd:string" minOccurs="0" msdata:Ordinal="1" />
                <xsd:element name="comment" type="xsd:string" minOccurs="0" msdata:Ordinal="2" />
              </xsd:sequence>
              <xsd:attribute name="name" type="xsd:string" use="required" msdata:Ordinal="1" />
              <xsd:attribute name="type" type="xsd:string" msdata:Ordinal="3" />
              <xsd:attribute name="mimetype" type="xsd:string" msdata:Ordinal="4" />
              <xsd:attribute ref="xml:space" />
            </xsd:complexType>
          </xsd:element>
          <xsd:element name="resheader">
            <xsd:complexType>
              <xsd:sequence>
                <xsd:element name="value" type="xsd:string" minOccurs="0" msdata:Ordinal="1" />
              </xsd:sequence>
              <xsd:attribute name="name" type="xsd:string" use="required" />
            </xsd:complexType>
          </xsd:element>
        </xsd:choice>
      </xsd:complexType>
    </xsd:element>
  </xsd:schema>
  <resheader name="resmimetype">
    <value>text/microsoft-resx</value>
  </resheader>
  <resheader name="version">
    <value>2.0</value>
  </resheader>
  <resheader name="reader">
    <value>System.Resources.ResXResourceReader, System.Windows.Forms, Version=4.0.0.0, Culture=neutral, PublicKeyToken=b77a5c561934e089</value>
  </resheader>
  <resheader name="writer">
    <value>System.Resources.ResXResourceWriter, System.Windows.Forms, Version=4.0.0.0, Culture=neutral, PublicKeyToken=b77a5c561934e089</value>
  </resheader>
"""


def _wrap(body: str) -> bytes:
    return (_RESX_DECLARATION + "<root>\n" + _RESX_SCHEMA + body + "</root>\n").encode(
        "utf-8"
    )


def resx_neutral() -> bytes:
    """Neutral (source) RESX with strings, composite placeholders, comments and typed data."""
    return _wrap(
        """  <data name="Greeting" xml:space="preserve">
    <value>Hello, {0}! You have {1,-10:N0} new messages.</value>
    <comment>Shown on the dashboard header.</comment>
  </data>
  <data name="LiteralBraces">
    <value>Use {{braces}} literally: {0}</value>
  </data>
  <data name="Appointment">
    <value>Appointment: {0:yyyy-MM-dd} at {1:HH:mm}</value>
  </data>
  <data name="Empty">
    <value></value>
  </data>
  <data name="Logo" type="System.Resources.ResXFileRef, System.Windows.Forms">
    <value>Resources\\logo.png;System.Drawing.Bitmap, System.Drawing, Version=4.0.0.0, Culture=neutral, PublicKeyToken=b03f5f7f11d50a3a</value>
  </data>
  <data name="Blob" type="System.Byte[], mscorlib" mimetype="application/x-microsoft.net.object.bytearray.base64">
    <value>iVBORw0KGgoAAAANSUhEUg==</value>
  </data>
  <data name="Point" type="System.Drawing.Point, System.Drawing">
    <value>10, 20</value>
  </data>
  <data name="SerializedObject" type="System.Collections.ArrayList, mscorlib" mimetype="application/x-microsoft.net.object.binary.base64">
    <value>AAEAAAD/////AQAAAAAAAAAEAQAAAA==</value>
  </data>
  <data name="NestedArray" type="System.Collections.ArrayList, mscorlib">
    <value>
      <ArrayOfString>
        <string>one</string>
        <string>two</string>
      </ArrayOfString>
    </value>
  </data>
"""
    )


def resx_inline_markup() -> bytes:
    return _wrap(
        """  <data name="RichText">
    <value>Read &lt;b&gt;more&lt;/b&gt; in &lt;a href="https://example.test"&gt;docs&lt;/a&gt;</value>
  </data>
  <data name="Percent" xml:space="preserve">
    <value>100% done: %s and %d</value>
  </data>
"""
    )


def resx_typed_string() -> bytes:
    """`type=` declarations that are still plain text vs. genuinely typed resources.

    `System.String` (bare, and assembly-qualified) is a plain translatable string, so it
    must produce segments. `Int32`, `Point`, `ResXFileRef`, `Byte[]` and serialized
    `ArrayList` payloads stay preserved, non-translatable resources.
    """
    return _wrap(
        """  <data name="Untyped">
    <value>Plain untyped string.</value>
  </data>
  <data name="TypedString" type="System.String">
    <value>Declared as System.String.</value>
  </data>
  <data name="QualifiedTypedString" type="System.String, mscorlib, Version=4.0.0.0, Culture=neutral, PublicKeyToken=b77a5c561934e089">
    <value>Assembly-qualified System.String.</value>
  </data>
  <data name="TypedInt" type="System.Int32, mscorlib">
    <value>42</value>
  </data>
  <data name="TypedPoint" type="System.Drawing.Point, System.Drawing">
    <value>10, 20</value>
  </data>
  <data name="TypedFileRef" type="System.Resources.ResXFileRef, System.Windows.Forms">
    <value>Resources\\icon.png;System.Drawing.Bitmap, System.Drawing</value>
  </data>
  <data name="TypedBinary" type="System.Byte[], mscorlib" mimetype="application/x-microsoft.net.object.bytearray.base64">
    <value>iVBORw0KGgoAAAANSUhEUg==</value>
  </data>
  <data name="SerializedGraph" type="System.Collections.ArrayList, mscorlib" mimetype="application/x-microsoft.net.object.binary.base64">
    <value>AAEAAAD/////AQAAAAAAAAAEAQAAAA==</value>
  </data>
  <data name="StringArray" type="System.String[], mscorlib">
    <value>
      <ArrayOfString>
        <string>alpha</string>
      </ArrayOfString>
    </value>
  </data>
"""
    )


def resx_comment_decoy() -> bytes:
    """XML comments that imitate markup must never be treated as real resources.

    Contains fake `<data>`/`<value>` elements inside comments, closing-tag-like text,
    comments before/between/after real resources, and a `>` inside a quoted attribute.
    """
    return _wrap(
        """  <!-- <data name="First" xml:space="preserve">
    <value>decoy one</value>
  </data> -->
  <!-- closing-tag-like text: </data> and </value> and </root> -->
  <data name="Greeting" xml:space="preserve">
    <value>Hello, {0}!</value>
    <comment>Greeting comment.</comment>
  </data>
  <!-- between resources: <data name="Second"><value>decoy two</value></data> -->
  <data name="Reminder" xml:space="preserve">
    <value>Reminder for {0:yyyy-MM-dd}</value>
  </data>
  <!-- trailing </data> -->
  <data name="Farewell" xml:space="preserve">
    <value>Goodbye</value>
  </data>
  <!-- <value>decoy three</value> -->
"""
    )


def resx_satellite_target() -> bytes:
    """`Strings.fa.resx` — already a target-language satellite resource."""
    return _wrap(
        """  <data name="Greeting">
    <value>سلام، {0}!</value>
  </data>
"""
    )


def resx_crlf() -> bytes:
    return resx_neutral().replace(b"\n", b"\r\n")


def resx_with_bom() -> bytes:
    return UTF8_BOM + resx_neutral()


def resx_duplicate_keys() -> bytes:
    return _wrap(
        """  <data name="Greeting">
    <value>First</value>
  </data>
  <data name="Greeting">
    <value>Second</value>
  </data>
"""
    )


def resx_missing_name() -> bytes:
    return _wrap(
        """  <data>
    <value>No key</value>
  </data>
"""
    )


def resx_malformed_xml() -> bytes:
    return _wrap(
        """  <data name="Broken">
    <value>Unclosed & this is not escaped</value>
  </data>
"""
    )


def resx_bad_placeholder() -> bytes:
    return _wrap(
        """  <data name="Broken">
    <value>Count: {0</value>
  </data>
"""
    )


def resx_lone_close_brace() -> bytes:
    return _wrap(
        """  <data name="Broken">
    <value>Closing } without opening</value>
  </data>
"""
    )


def resx_invalid_alignment() -> bytes:
    return _wrap(
        """  <data name="Broken">
    <value>Bad: {0,abc}</value>
  </data>
"""
    )


def resx_xxe() -> bytes:
    return (
        b'<?xml version="1.0" encoding="utf-8"?>\n'
        b'<!DOCTYPE root [\n'
        b'  <!ENTITY xxe SYSTEM "file:///etc/passwd">\n'
        b"]>\n"
        b"<root>\n"
        b'  <data name="Leak"><value>&xxe;</value></data>\n'
        b"</root>\n"
    )


def resx_deeply_nested(depth: int = 400) -> bytes:
    inner = (
        '<data name="Deep"><value>'
        + ("<a>" * depth)
        + "text"
        + ("</a>" * depth)
        + "</value></data>\n"
    )
    return (_RESX_DECLARATION + "<root>\n" + inner + "</root>\n").encode("utf-8")


def resx_wrong_root() -> bytes:
    return (_RESX_DECLARATION + '<configuration><data name="x"><value>y</value></data></configuration>\n').encode(
        "utf-8"
    )


def resx_utf16() -> bytes:
    return resx_neutral().decode("utf-8").encode("utf-16")


def resx_many_resources(count: int) -> bytes:
    body = "".join(
        f'  <data name="Key.{i}"><value>Value {i} for {{0}}</value></data>\n'
        for i in range(count)
    )
    return _wrap(body)
