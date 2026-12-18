<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="UTF-8">
<title>TBC 報告產生器 - 測試</title>
<style>
  body { font-family: sans-serif; max-width: 700px; margin: 30px auto; padding: 0 15px; }
  label { display: block; margin: 10px 0 3px; font-weight: bold; }
  input { width: 100%; padding: 6px; box-sizing: border-box; }
  .sample-row { display: flex; gap: 10px; margin-bottom: 8px; }
  .sample-row input { flex: 1; }
  button { margin-top: 15px; padding: 10px 20px; cursor: pointer; }
  .add { background: #eee; }
  .gen { background: #2d7; color: #fff; border: none; }
  h3 { margin-top: 25px; }
</style>
</head>
<body>

<h2>TBC 報告產生器</h2>

<label>Job Number</label>
<input id="job_number" value="TEST-123">

<label>Sampling Date</label>
<input id="date" value="2026-09-05">

<label>Client</label>
<input id="client" value="ABC Company">

<label>Type of Sampler</label>
<input id="sampler" value="Air Sampler X">

<label>Sample Location</label>
<input id="location" value="Room A">

<h3>Samples</h3>
<div id="samples">
  <div class="sample-row">
    <input class="sid" placeholder="Sample ID" value="SP01">
    <input class="svol" placeholder="Volume (L)" value="500">
  </div>
  <div class="sample-row">
    <input class="sid" placeholder="Sample ID" value="SP02">
    <input class="svol" placeholder="Volume (L)" value="500">
  </div>
  <div class="sample-row">
    <input class="sid" placeholder="Sample ID" value="SP03">
    <input class="svol" placeholder="Volume (L)" value="500">
  </div>
</div>

<button class="add" onclick="addRow()">+ 新增樣本</button>
<br>
<button class="gen" onclick="generate()">產生報告</button>

<script>
function addRow() {
  const div = document.createElement('div');
  div.className = 'sample-row';
  div.innerHTML = '<input class="sid" placeholder="Sample ID">'
                + '<input class="svol" placeholder="Volume (L)">';
  document.getElementById('samples').appendChild(div);
}

function generate() {
  // 收集樣本
  const samples = [];
  document.querySelectorAll('.sample-row').forEach(row => {
    const id  = row.querySelector('.sid').value.trim();
    const vol = row.querySelector('.svol').value.trim();
    if (id) samples.push({ id: id, vol: vol });
  });

  const data = {
    job_number: document.getElementById('job_number').value,
    date:       document.getElementById('date').value,
    client:     document.getElementById('client').value,
    sampler:    document.getElementById('sampler').value,
    location:   document.getElementById('location').value,
    samples:    samples
  };

  // 送到 fill_report.php 並下載回傳的檔案
  fetch('fill_report.php', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data)
  })
  .then(res => {
    if (!res.ok) return res.text().then(t => { throw new Error(t); });
    return res.blob();
  })
  .then(blob => {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = data.date + '-' + data.location + '-TBC.docx';
    a.click();
    URL.revokeObjectURL(url);
  })
  .catch(err => alert('產生失敗：\n' + err.message));
}
</script>

</body>
</html>