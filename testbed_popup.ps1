Add-Type -AssemblyName System.Windows.Forms
$form = New-Object System.Windows.Forms.Form
$form.Text = 'win-fast popup test'
$form.Size = New-Object System.Drawing.Size(520, 300)
$form.StartPosition = 'CenterScreen'
$box = New-Object System.Windows.Forms.TextBox
$box.AccessibleName = 'Eingabe'
$box.Location = New-Object System.Drawing.Point(20, 20)
$box.Width = 440
$ok = New-Object System.Windows.Forms.Button
$ok.Text = 'Uebernehmen'
$ok.Location = New-Object System.Drawing.Point(20, 60)
$ok.Visible = $false
$log = New-Object System.Windows.Forms.Label
$log.AutoSize = $true
$log.Location = New-Object System.Drawing.Point(20, 200)
$log.Text = 'Protokoll:'
$cookieText = New-Object System.Windows.Forms.Label
$cookieText.AutoSize = $true
$cookieText.Text = 'Wir verwenden Cookies, um die Seite zu verbessern.'
$cookieText.Location = New-Object System.Drawing.Point(20, 110)
$accept = New-Object System.Windows.Forms.Button
$accept.Text = 'Alle akzeptieren'
$accept.Width = 140
$accept.Location = New-Object System.Drawing.Point(20, 140)
$reject = New-Object System.Windows.Forms.Button
$reject.Text = 'Alle ablehnen'
$reject.Width = 140
$reject.Location = New-Object System.Drawing.Point(180, 140)
$hideCookies = { $cookieText.Visible = $false; $accept.Visible = $false; $reject.Visible = $false; $ok.Visible = $true }
$accept.Add_Click({ $log.Text += ' Cookies=AKZEPTIERT'; & $hideCookies })
$reject.Add_Click({ $log.Text += ' Cookies=abgelehnt'; & $hideCookies })
$ok.Add_Click({ $log.Text += ' Text=' + $box.Text })
$form.Controls.AddRange(@($box, $ok, $log, $cookieText, $accept, $reject))
$popup = New-Object System.Windows.Forms.Form
$popup.Text = 'example.com bittet Sie'
$popup.Size = New-Object System.Drawing.Size(380, 170)
$popup.StartPosition = 'Manual'
$popup.Location = New-Object System.Drawing.Point(60, 60)
$popup.TopMost = $true
$msg = New-Object System.Windows.Forms.Label
$msg.AutoSize = $true
$msg.Text = 'example.com möchte: Benachrichtigungen anzeigen'
$msg.Location = New-Object System.Drawing.Point(15, 15)
$allow = New-Object System.Windows.Forms.Button
$allow.Text = 'Zulassen'
$allow.Location = New-Object System.Drawing.Point(15, 60)
$block = New-Object System.Windows.Forms.Button
$block.Text = 'Blockieren'
$block.Location = New-Object System.Drawing.Point(110, 60)
$close = New-Object System.Windows.Forms.Button
$close.Text = 'Schließen'
$close.Location = New-Object System.Drawing.Point(205, 60)
$allow.Add_Click({ $log.Text += ' Benachrichtigung=ZUGELASSEN'; $popup.Close() })
$block.Add_Click({ $log.Text += ' Benachrichtigung=blockiert'; $popup.Close() })
$close.Add_Click({ $log.Text += ' Benachrichtigung=geschlossen'; $popup.Close() })
$popup.Controls.AddRange(@($msg, $allow, $block, $close))
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 1500
$timer.Add_Tick({ $timer.Stop(); $popup.Show(); $popup.Activate() })
$form.Add_Shown({ $timer.Start() })
[void]$form.ShowDialog()
