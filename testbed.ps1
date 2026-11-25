Add-Type -AssemblyName System.Windows.Forms
$form = New-Object System.Windows.Forms.Form
$form.Text = 'win-fast testbed'
$form.Size = New-Object System.Drawing.Size(420, 220)
$form.StartPosition = 'CenterScreen'
$form.TopMost = $true
$box = New-Object System.Windows.Forms.TextBox
$box.Name = 'eingabe'
$box.AccessibleName = 'Eingabe'
$box.Location = New-Object System.Drawing.Point(20, 20)
$box.Width = 360
$ok = New-Object System.Windows.Forms.Button
$ok.Name = 'uebernehmen'
$ok.Text = 'Uebernehmen'
$ok.Location = New-Object System.Drawing.Point(20, 60)
$out = New-Object System.Windows.Forms.Label
$out.Name = 'ergebnis'
$out.AutoSize = $true
$out.Text = 'Ergebnis: -'
$out.Location = New-Object System.Drawing.Point(20, 100)
$close = New-Object System.Windows.Forms.Button
$close.Name = 'schliessen'
$close.Text = 'Schliessen'
$close.Location = New-Object System.Drawing.Point(140, 60)
$ok.Add_Click({ $out.Text = 'Ergebnis: ' + $box.Text })
$close.Add_Click({ $form.Close() })
$form.Controls.AddRange(@($box, $ok, $out, $close))
[void]$form.ShowDialog()
