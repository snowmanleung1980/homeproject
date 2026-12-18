<?php
require_once __DIR__ . '/config/auth.php';
start_sess();
$data = load_data();
?>
<!doctype html><html lang="zh-HK"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TBC 工具台</title><link rel="stylesheet" href="assets/style.css">
</head><body>
<header class="topbar">
  <div class="brand">🛠️ TBC 工具台</div>
  <nav class="tabs">
  <?php foreach ($data['tabs'] as $t): if (empty($t['enabled'])) continue;
        $locked = !can_access($t); ?>
    <button class="tab <?= $locked?'locked':'' ?>"
            data-id="<?= htmlspecialchars($t['id']) ?>"
            data-src="<?= $locked?'':htmlspecialchars($t['src']) ?>">
      <span class="ico"><?= htmlspecialchars($t['icon'] ?? '📄') ?></span>
      <span class="name"><?= htmlspecialchars($t['name']) ?></span>
      <?php if ($locked): ?><span class="lock">🔒</span><?php endif; ?>
    </button>
  <?php endforeach; ?>
  </nav>
  <div class="right">
    <?php if (is_admin()): ?>
      <a class="btn" href="admin/">⚙️ 管理</a><a class="btn" href="logout.php">登出</a>
    <?php else: ?>
      <a class="btn" href="admin/login.php">管理員</a>
    <?php endif; ?>
  </div>
</header>
<main>
  <iframe id="viewer" name="viewer" src="about:blank"></iframe>
  <div id="welcome" class="welcome">請選擇上方分頁</div>
</main>
<div id="pwModal" class="modal hidden"><div class="modal-box">
  <h3 id="pwTitle">輸入分頁密碼</h3>
  <input type="password" id="pwInput" placeholder="密碼">
  <div id="pwErr" class="err"></div>
  <div class="modal-actions"><button id="pwCancel">取消</button><button id="pwOk">解鎖</button></div>
</div></div>
<script src="assets/app.js"></script>
</body></html>