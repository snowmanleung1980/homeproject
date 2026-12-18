<?php require __DIR__.'/config/auth.php'; start_sess(); session_destroy();
header('Location: index.php');