<?php
declare(strict_types=1);
require_once __DIR__ . '/config.php';

function out(int $status, $data, array $headers=[]): void {
    http_response_code($status);
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    foreach ($headers as $k=>$v) header("$k: $v");
    echo json_encode($data, JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES);
    exit;
}
function fail(string $message, int $status=400): void { out($status, ['error'=>$message]); }
function db(): PDO {
    static $pdo=null;
    if (!$pdo) {
        $dsn='mysql:host='.DB_HOST.';port='.DB_PORT.';dbname='.DB_NAME.';charset=utf8mb4';
        $pdo=new PDO($dsn, DB_USER, DB_PASSWORD, [
            PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,
            PDO::ATTR_DEFAULT_FETCH_MODE=>PDO::FETCH_ASSOC,
            PDO::ATTR_EMULATE_PREPARES=>false
        ]);
    }
    return $pdo;
}
function body(): array {
    $raw=file_get_contents('php://input');
    if (!$raw || strlen($raw)>24*1024*1024) fail('Data JSON wajib dikirim atau ukurannya terlalu besar.');
    $d=json_decode($raw,true);
    if (!is_array($d)) fail('Format JSON tidak valid.');
    return $d;
}
function uid(string $prefix): string { return $prefix.'-'.bin2hex(random_bytes(16)); }
function now_utc(): string { return gmdate('Y-m-d\TH:i:s\Z'); }
function current_user(): ?array {
    if (empty($_SESSION['rsi_user_id'])) return null;
    $q=db()->prepare('SELECT id, username, role FROM users WHERE id=?');
    $q->execute([$_SESSION['rsi_user_id']]); $u=$q->fetch();
    return $u ?: null;
}
function require_user(): array {
    $u=current_user(); if (!$u) fail('Silakan login terlebih dahulu.',401); return $u;
}
function image_data($value, int $max=0): string {
    if (!is_string($value)) fail('Format gambar tidak valid.');
    if ($value==='') return '';
    if (!preg_match('~^data:image/(jpeg|png|webp);base64,([A-Za-z0-9+/]*={0,2})$~',$value,$m)) fail('Gambar harus berupa data URL JPEG, PNG, atau WebP.');
    $bin=base64_decode($m[2],true);
    if ($bin===false) fail('Data gambar tidak valid.');
    if ($max && strlen($bin)>$max) fail('Ukuran gambar melebihi batas.');
    return $value;
}
function schedule_empty(): array {
    $days=['Senin','Selasa','Rabu','Kamis','Jumat','Sabtu','Minggu'];
    return array_map(fn($d)=>['day'=>$d,'sessions'=>[]],$days);
}
function validate_schedule($value): array {
    if (!is_array($value)) fail('Jadwal harus berupa daftar hari.');
    $days=['Senin','Selasa','Rabu','Kamis','Jumat','Sabtu','Minggu']; $given=[];
    foreach($value as $e) {
        if (!is_array($e)||!in_array($e['day']??'', $days,true)) fail('Nama hari pada jadwal tidak valid.');
        $day=$e['day']; if(isset($given[$day])) fail("Jadwal $day tercantum lebih dari sekali.");
        if(!is_array($e['sessions']??null)) fail("Sesi jadwal $day tidak valid.");
        $sessions=[];
        foreach($e['sessions'] as $s) {
            $a=$s['start']??''; $b=$s['end']??'';
            if(!is_string($a)||!preg_match('/^(?:[01]\d|2[0-3]):[0-5]\d$/',$a)) fail("Jam mulai jadwal $day tidak valid.");
            if(!is_string($b)||!preg_match('/^(?:[01]\d|2[0-3]):[0-5]\d$/',$b)) fail("Jam selesai jadwal $day tidak valid.");
            if($a>=$b) fail("Jam selesai jadwal $day harus setelah jam mulai.");
            $sessions[]=['start'=>$a,'end'=>$b];
        }
        $given[$day]=['day'=>$day,'sessions'=>$sessions];
    }
    return array_map(fn($d)=>$given[$d]??['day'=>$d,'sessions'=>[]],$days);
}
function get_doctors(): array {
    $rows=db()->query('SELECT id,name,specialty,bio,photo_data_url,is_default,sort_order FROM doctors ORDER BY sort_order,name')->fetchAll();
    $s=[]; foreach(db()->query('SELECT doctor_id,days_json FROM doctor_schedules') as $r) $s[$r['doctor_id']]=json_decode($r['days_json'],true) ?: schedule_empty();
    $out=[];
    foreach($rows as $r) {
        $schedule=$s[$r['id']]??schedule_empty(); $count=0;
        foreach($schedule as $d) if(!empty($d['sessions'])) $count++;
        $out[]=['id'=>$r['id'],'name'=>$r['name'],'specialty'=>$r['specialty'],'bio'=>$r['bio'],'photo'=>$r['photo_data_url'],'isDefault'=>(bool)$r['is_default'],'practiceDays'=>$count,'schedule'=>$schedule];
    }
    return $out;
}
function article_json(array $r): array {
    return ['id'=>$r['id'],'title'=>$r['title'],'body'=>$r['body'],'date'=>$r['publish_date'],'cover'=>$r['cover_data_url'],'createdAt'=>$r['created_at']];
}
function media_response(string $mime, string $data): void {
    $size=strlen($data); $start=0; $end=$size-1; $status=200;
    if(isset($_SERVER['HTTP_RANGE']) && preg_match('/bytes=(\d*)-(\d*)/',$_SERVER['HTTP_RANGE'],$m)) {
        if($m[1]==='' && $m[2]!=='') { $suffix=(int)$m[2]; $start=max(0,$size-$suffix); }
        else { $start=(int)$m[1]; if(isset($m[2])&&$m[2]!=='') $end=min($end,(int)$m[2]); }
        if($start>$end||$start>=$size) { http_response_code(416); header("Content-Range: bytes */$size"); exit; }
        $status=206;
    }
    http_response_code($status); header('Content-Type: '.$mime); header('Accept-Ranges: bytes');
    header('Content-Length: '.($end-$start+1)); header('X-Content-Type-Options: nosniff');
    if($status===206) header("Content-Range: bytes $start-$end/$size");
    echo substr($data,$start,$end-$start+1); exit;
}

$method = $_SERVER['REQUEST_METHOD'] ?? 'GET';

// Endpoint dikirim langsung oleh aturan rewrite Apache
$path = $_GET['route'] ?? '';

if (!is_string($path) || $path === '') {
    fail('Route API tidak diterima oleh Apache.', 404);
}

$parts = array_values(
    array_filter(
        explode('/', trim($path, '/')),
        'strlen'
    )
);

if (($parts[0] ?? '') !== 'api') {
    fail('Endpoint tidak ditemukan: ' . $path, 404);
}

$resource = $parts[1] ?? '';
$id = $parts[2] ?? '';
$tail = $parts[3] ?? '';

try {
    if($method==='OPTIONS'){ http_response_code(204); exit; }
    if($method==='GET' && $resource==='health') out(200,['status'=>'ok','database'=>DB_NAME]);
    if($method==='GET' && $resource==='me') { $u=current_user(); if(!$u) fail('Silakan login terlebih dahulu.',401); out(200,['username'=>$u['username'],'role'=>$u['role']]); }
    if($method==='POST' && $resource==='login') {
        $d=body(); $username=trim((string)($d['username']??'')); $password=(string)($d['password']??'');
        if($username===''||$password===''||strlen($username)>100||strlen($password)>256) fail('Username dan password wajib diisi.');
        $q=db()->prepare('SELECT id,username,role,password_hash FROM users WHERE username=?'); $q->execute([$username]); $u=$q->fetch();
        if(!$u || !password_verify($password,$u['password_hash'])) fail('Username atau password salah.',401);
        session_regenerate_id(true); $_SESSION['rsi_user_id']=$u['id'];
        out(200,['username'=>$u['username'],'role'=>$u['role']],['Set-Cookie'=>session_name().'='.session_id().'; Path=/; HttpOnly; SameSite=Strict'.(COOKIE_SECURE?'; Secure':'')]);
    }
    if($method==='POST' && $resource==='logout') { $_SESSION=[]; if(session_id()) session_destroy(); out(200,['loggedOut'=>true],['Set-Cookie'=>session_name().'=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict']); }

    if($method==='GET' && $resource==='articles') {
        $rows=db()->query('SELECT id,title,body,publish_date,cover_data_url,created_at FROM articles ORDER BY created_at DESC,id DESC')->fetchAll();
        out(200,array_map('article_json',$rows));
    }
    if($method==='GET' && $resource==='doctors') out(200,get_doctors());
    if($method==='GET' && $resource==='schedules') {
        $result=[]; foreach(db()->query('SELECT doctor_id,days_json FROM doctor_schedules') as $r) $result[$r['doctor_id']]=json_decode($r['days_json'],true);
        out(200,(object)$result);
    }
    if($method==='GET' && $resource==='reels' && !$id) {
        $rows=db()->query('SELECT id,title,created_at FROM reels ORDER BY created_at DESC,id DESC')->fetchAll();
        out(200,array_map(fn($r)=>['id'=>$r['id'],'title'=>$r['title'],'videoPath'=>"/api/reels/{$r['id']}/video",'createdAt'=>$r['created_at']],$rows));
    }
    if($method==='GET' && $resource==='promos' && !$id) {
        $rows=db()->query('SELECT id,title,start_date,end_date,created_at FROM promos ORDER BY created_at DESC,id DESC')->fetchAll(); $today=date('Y-m-d');
        out(200,array_map(fn($r)=>['id'=>$r['id'],'title'=>$r['title'],'bannerPath'=>"/api/promos/{$r['id']}/banner",'startDate'=>$r['start_date'],'endDate'=>$r['end_date'],'createdAt'=>$r['created_at'],'isActive'=>$r['start_date']<=$today&&$today<=$r['end_date']],$rows));
    }
    if($method==='GET' && $resource==='reels' && $tail==='video') {
        $q=db()->prepare('SELECT mime_type,video_data FROM reels WHERE id=?'); $q->execute([$id]); $r=$q->fetch(); if(!$r) fail('Reels tidak ditemukan.',404); media_response($r['mime_type'],$r['video_data']);
    }
    if($method==='GET' && $resource==='promos' && $tail==='banner') {
        $q=db()->prepare('SELECT banner_mime_type,banner_data FROM promos WHERE id=?'); $q->execute([$id]); $r=$q->fetch(); if(!$r) fail('Promo tidak ditemukan.',404);
        header('Content-Type: '.$r['banner_mime_type']); header('Content-Length: '.strlen($r['banner_data'])); header('Cache-Control: private, max-age=3600'); echo $r['banner_data']; exit;
    }

    require_user();
    if($method==='POST' && $resource==='articles') {
        $d=body(); $title=trim((string)($d['title']??'')); $bodytext=trim((string)($d['body']??'')); $date=$d['date']??'';
        if(!$title||!$bodytext||!preg_match('/^\d{4}-\d{2}-\d{2}$/',(string)$date)) fail('Judul, isi, dan tanggal artikel wajib diisi.');
        $cover=image_data($d['cover']??''); $aid=$d['id']??uid('article'); $created=$d['createdAt']??now_utc();
        $q=db()->prepare('INSERT INTO articles(id,title,body,publish_date,cover_data_url,created_at) VALUES(?,?,?,?,?,?)'); $q->execute([$aid,$title,$bodytext,$date,$cover,$created]);
        out(201,['id'=>$aid,'title'=>$title,'body'=>$bodytext,'date'=>$date,'cover'=>$cover,'createdAt'=>$created]);
    }
    if($method==='POST' && $resource==='doctors') {
        $d=body(); $name=trim((string)($d['name']??'')); $specialty=trim((string)($d['specialty']??'')); $bio=trim((string)($d['bio']??'')); if(!$name||!$specialty) fail('Nama dokter dan spesialisasi wajib diisi.');
        $photo=image_data($d['photo']??''); $did=uid('doctor'); $now=now_utc();
        $q=db()->query('SELECT COALESCE(MAX(sort_order),-1)+1 FROM doctors'); $order=(int)$q->fetchColumn();
        $q=db()->prepare('INSERT INTO doctors(id,name,specialty,bio,photo_data_url,is_default,sort_order,created_at,updated_at) VALUES(?,?,?,?,?,0,?,?,?)'); $q->execute([$did,$name,$specialty,$bio,$photo,$order,$now,$now]);
        $q=db()->prepare('INSERT INTO doctor_schedules(doctor_id,days_json) VALUES(?,?)'); $q->execute([$did,json_encode(schedule_empty(),JSON_UNESCAPED_UNICODE)]);
        foreach(get_doctors() as $doc) if($doc['id']===$did) out(201,$doc);
    }
    if($method==='POST' && $resource==='reels') {
        $d=body(); $title=trim((string)($d['title']??'')); $video=$d['video']??'';
        if(!$title||!is_string($video)||!preg_match('~^data:video/(mp4|webm);base64,([A-Za-z0-9+/]*={0,2})$~',$video,$m)) fail('Judul dan video MP4/WebM wajib diisi.');
        $bin=base64_decode($m[2],true); if(!$bin||strlen($bin)>16*1024*1024) fail('Video kosong atau melebihi 16 MB.');
        $rid=uid('reel'); $created=now_utc(); $mime='video/'.$m[1];
        $q=db()->prepare('INSERT INTO reels(id,title,mime_type,video_data,created_at) VALUES(?,?,?,?,?)'); $q->execute([$rid,$title,$mime,$bin,$created]);
        out(201,['id'=>$rid,'title'=>$title,'videoPath'=>"/api/reels/$rid/video",'createdAt'=>$created]);
    }
    if($method==='POST' && $resource==='promos') {
        $d=body(); $title=trim((string)($d['title']??'')); $a=$d['startDate']??''; $b=$d['endDate']??''; $banner=$d['banner']??'';
        if(!$title||!preg_match('/^\d{4}-\d{2}-\d{2}$/',(string)$a)||!preg_match('/^\d{4}-\d{2}-\d{2}$/',(string)$b)||$b<$a) fail('Judul dan tanggal promo tidak valid.');
        if(!preg_match('~^data:image/(jpeg|png|webp);base64,([A-Za-z0-9+/]*={0,2})$~',(string)$banner,$m)) fail('Banner promo wajib berupa JPEG, PNG, atau WebP.');
        $bin=base64_decode($m[2],true); if(!$bin||strlen($bin)>8*1024*1024) fail('Banner kosong atau melebihi 8 MB.');
        $pid=uid('promo'); $created=now_utc(); $mime='image/'.$m[1]; if($m[1]==='jpeg') $mime='image/jpeg';
        $q=db()->prepare('INSERT INTO promos(id,title,banner_mime_type,banner_data,start_date,end_date,created_at) VALUES(?,?,?,?,?,?,?)'); $q->execute([$pid,$title,$mime,$bin,$a,$b,$created]);
        out(201,['id'=>$pid,'title'=>$title,'bannerPath'=>"/api/promos/$pid/banner",'startDate'=>$a,'endDate'=>$b,'createdAt'=>$created]);
    }
    if($method==='PUT' && $resource==='doctors' && $id && $tail==='photo') {
        $d=body(); $photo=image_data($d['photo']??''); $q=db()->prepare('UPDATE doctors SET photo_data_url=?,updated_at=? WHERE id=?'); $q->execute([$photo,now_utc(),$id]); if(!$q->rowCount()) fail('Dokter tidak ditemukan.',404); out(200,['id'=>$id,'photo'=>$photo]);
    }
    if($method==='PUT' && $resource==='doctors' && $id && !$tail) {
        $d=body(); $name=trim((string)($d['name']??'')); $spec=trim((string)($d['specialty']??'')); $bio=trim((string)($d['bio']??'')); if(!$name||!$spec) fail('Nama dokter dan spesialisasi wajib diisi.');
        $q=db()->prepare('UPDATE doctors SET name=?,specialty=?,bio=?,updated_at=? WHERE id=?'); $q->execute([$name,$spec,$bio,now_utc(),$id]); if(!$q->rowCount()) fail('Dokter tidak ditemukan.',404);
        foreach(get_doctors() as $doc) if($doc['id']===$id) out(200,$doc); fail('Dokter tidak ditemukan.',404);
    }
    if($method==='PUT' && $resource==='schedules' && $id) {
        $d=body(); $sch=validate_schedule($d['schedule']??null);
        $q=db()->prepare('SELECT 1 FROM doctors WHERE id=?'); $q->execute([$id]); if(!$q->fetch()) fail('Dokter tidak ditemukan.',404);
        $q=db()->prepare('INSERT INTO doctor_schedules(doctor_id,days_json) VALUES(?,?) ON DUPLICATE KEY UPDATE days_json=VALUES(days_json)'); $q->execute([$id,json_encode($sch,JSON_UNESCAPED_UNICODE)]);
        out(200,['doctorId'=>$id,'schedule'=>$sch]);
    }
    if($method==='DELETE' && $id && in_array($resource,['articles','doctors','reels','promos'],true)) {
        if($resource==='doctors') { $q=db()->prepare('DELETE FROM doctor_schedules WHERE doctor_id=?'); $q->execute([$id]); }
        $q=db()->prepare("DELETE FROM `$resource` WHERE id=?"); $q->execute([$id]); if(!$q->rowCount()) fail('Data tidak ditemukan.',404); out(200,['deleted'=>$id]);
    }
    if($method==='POST' && $resource==='legacy-import') out(200,['migrated'=>false,'reason'=>'Migrasi otomatis tidak dijalankan oleh backend PHP.']);
    fail('Endpoint tidak ditemukan.',404);
} catch(PDOException $e) {
    error_log('RSI DB error: '.$e->getMessage());
    if(str_contains($e->getMessage(),'Duplicate')) fail('Data dengan identitas tersebut sudah ada.',409);
    fail('Operasi database gagal. Pastikan database dan tabel sudah diimpor.',500);
} catch(Throwable $e) {
    error_log('RSI API error: '.$e->getMessage());
    fail('Terjadi kesalahan pada server.',500);
}
