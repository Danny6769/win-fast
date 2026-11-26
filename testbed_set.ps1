Add-Type -AssemblyName System.Windows.Forms
$form = New-Object System.Windows.Forms.Form
$form.Text = 'win-fast setbed'
$form.Size = New-Object System.Drawing.Size(460, 420)
$form.StartPosition = 'Manual'
$form.Location = New-Object System.Drawing.Point(120, 120)
$form.ShowInTaskbar = $true
$box = New-Object System.Windows.Forms.TextBox
$box.Name = 'eingabe'
$box.AccessibleName = 'Eingabe'
$box.Location = New-Object System.Drawing.Point(20, 20)
$box.Width = 400
$check = New-Object System.Windows.Forms.CheckBox
$check.Name = 'haken'
$check.Text = 'Newsletter'
$check.Location = New-Object System.Drawing.Point(20, 55)
$track = New-Object System.Windows.Forms.TrackBar
$track.Name = 'regler'
$track.AccessibleName = 'Lautstaerke'
$track.Minimum = 0
$track.Maximum = 100
$track.Location = New-Object System.Drawing.Point(20, 85)
$track.Width = 400
$combo = New-Object System.Windows.Forms.ComboBox
$combo.Name = 'auswahl'
$combo.AccessibleName = 'Farbe'
$combo.DropDownStyle = 'DropDownList'
[void]$combo.Items.AddRange(@('Rot', 'Gruen', 'Blau', 'Gelb'))
$combo.SelectedIndex = 0
$combo.Location = New-Object System.Drawing.Point(20, 140)
$combo.Width = 200
$list = New-Object System.Windows.Forms.ListBox
$list.Name = 'liste'
$list.AccessibleName = 'Zeilen'
$list.Location = New-Object System.Drawing.Point(20, 175)
$list.Size = New-Object System.Drawing.Size(200, 100)
1..80 | ForEach-Object { [void]$list.Items.Add("Zeile $_") }
$off = New-Object System.Windows.Forms.Button
$off.Name = 'gesperrt'
$off.Text = 'Gesperrt'
$off.Enabled = $false
$off.Location = New-Object System.Drawing.Point(240, 175)
$ok = New-Object System.Windows.Forms.Button
$ok.Name = 'uebernehmen'
$ok.Text = 'Uebernehmen'
$ok.Location = New-Object System.Drawing.Point(20, 290)
$ok.Width = 110
$close = New-Object System.Windows.Forms.Button
$close.Name = 'schliessen'
$close.Text = 'Schliessen'
$close.Location = New-Object System.Drawing.Point(140, 290)
$out = New-Object System.Windows.Forms.Label
$out.Name = 'ergebnis'
$out.AutoSize = $true
$out.Text = 'Ergebnis: -'
$out.Location = New-Object System.Drawing.Point(20, 330)
$state = { $out.Text = 'Ergebnis: text=' + $box.Text + ' haken=' + $check.Checked + ' regler=' + $track.Value + ' farbe=' + $combo.Text + ' top=' + $list.TopIndex + ' fokus=' + $form.ContainsFocus }
$ok.Add_Click($state)
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 150
$timer.Add_Tick($state)
$timer.Start()
$close.Add_Click({ $form.Close() })
$form.Controls.AddRange(@($box, $check, $track, $combo, $list, $off, $ok, $close, $out))
[void]$form.ShowDialog()
