# WSL端口转发 - 自动获取WSL IP
$wslIP = (wsl hostname -I).Trim().Split(" ")[0]
Write-Host "WSL IP: $wslIP"

# 清除旧规则
netsh interface portproxy reset

# 添加转发
netsh interface portproxy add v4tov4 listenport=8767 listenaddress=0.0.0.0 connectport=8767 connectaddress=$wslIP
netsh interface portproxy add v4tov4 listenport=11434 listenaddress=0.0.0.0 connectport=11434 connectaddress=$wslIP

Write-Host "转发完成:"
netsh interface portproxy show v4tov4
