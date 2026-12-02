<?php
/* Included only after the authenticated panel session is checked. */
if(!defined('KLIO_ACCESS')||!is_auth()){http_response_code(403);exit;}
require_once $API_DIR.'/client-profile.php';
function panel_client_profile(){
    global $DATA_DIR;
    echo '<h1>Карточка клиента<small><a href="index.php?p=leads">← Заявки</a></small></h1>';
    try{$p=klio_cp_build($DATA_DIR,$_GET['kind']??'',$_GET['id']??'');}
    catch(InvalidArgumentException $e){http_response_code(400);echo '<div class="panel">Некорректная ссылка.</div>';return;}
    catch(OutOfBoundsException $e){http_response_code(404);echo '<div class="panel">Запись не найдена.</div>';return;}
    catch(Throwable $e){echo '<div class="panel">Данные временно недоступны. Обновите страницу.</div>';return;}
    $c=$p['customer'];$sum=$p['summary'];
    echo '<div class="panel" id="klioClientProfile"><h2>'.e($c['name']??'Без имени').'</h2><p>'.e($c['phone']??'').'</p>';
    if($p['identity']==='unlinked')echo '<p>Гостевая или старая запись. История показана только по связанной заявке. Объединение по телефону не выполняется.</p>';
    elseif($p['account_status']!=='available')echo '<p>Личный кабинет недоступен. Показаны связанные данные CRM.</p>';
    else{
        echo '<p>Личный кабинет · телефон не верифицирован</p>';
        if(!empty($c['birthday']))echo '<p>Дата рождения: '.e($c['birthday']).'</p>';
        if(!empty($c['created']))echo '<p>Регистрация: '.e(date('d.m.Y',(int)$c['created'])).'</p>';
    }
    echo '</div><div class="cards"><div class="stat"><b>'.(int)$sum['completed'].'</b><span>оказанных услуг (записей)</span></div><div class="stat"><b>'.number_format($sum['paid'],0,',',' ').' ₽</b><span>оплата завершённых посещений</span></div><div class="stat"><b>'.(int)$sum['upcoming'].'</b><span>предстоящих посещений</span></div></div>';
    echo '<div class="panel" id="klioClientCoupons"><h2>Скидки и подарки</h2>';
    if($p['coupon_status']==='unlinked')echo '<p>Нет привязки к личному кабинету.</p>';
    elseif($p['coupon_status']==='unavailable')echo '<p>Данные купонов временно недоступны.</p>';
    elseif(!$p['coupons'])echo '<p>Купонов нет.</p>';
    $names=['hair'=>'Парикмахерский зал','manicure'=>'Маникюр','pedicure'=>'Педикюр','massage'=>'Массаж','cosmetology'=>'Косметология','brows'=>'Макияж и брови','tan'=>'Солярий','spa'=>'СПА'];
    $states=['active'=>'Доступен','reserved'=>'Зарезервирован','used'=>'Использован','expired'=>'Истёк','canceled'=>'Отменён'];
    foreach($p['coupons'] as $v)echo '<div class="lead"><b>'.e($names[$v['service']]??$v['service']).' · '.e($v['title']).'</b><p>'.e($states[$v['effective_status']]??$v['effective_status']).' · до '.e($v['expires']).(!empty($v['test_campaign'])?' · тестовый розыгрыш':'').'</p></div>';
    echo '<small>Просмотр. Применение и списание — на этапе системы лояльности.</small></div>';
    echo '<div class="panel" id="klioClientVisits"><h2>История посещений и записей</h2>';
    $states=['confirmed'=>'Подтверждена','completed'=>'Услуга оказана','canceled'=>'Отменена','noshow'=>'Клиент не пришёл','deleted'=>'Удалена'];
    if(!$p['visits'])echo '<p>Связанных посещений пока нет.</p>';
    foreach($p['visits'] as $v){
        echo '<div class="lead"><b>'.e($v['service']?:'Запись').'</b> · '.e($states[$v['state']]??$v['state']).'<p>'.e($v['date']).' '.e($v['start']).'–'.e($v['end']).' · '.e($v['master']).'</p>';
        if($v['price']!==null)echo '<p>Стоимость: '.e($v['price']).' ₽</p>';
        if($v['paid']!==null)echo '<p>Получено от клиента: '.e($v['paid']).' ₽</p>';
        echo '<a class="btn ghost sm" href="index.php?p=salon&amp;open='.rawurlencode($v['id']).'">'.($v['state']==='deleted'?'История записи':'Открыть запись').'</a></div>';
    }
    echo '</div><div class="panel" id="klioClientRequests"><h2>История заявок</h2>';
    $states=['new'=>'Новая','called'=>'Перезвонили','booked'=>'Записан','done'=>'Обработана','cancel'=>'Отмена','deleted'=>'Удалена'];
    if(!$p['requests'])echo '<p>Связанных заявок пока нет.</p>';
    foreach($p['requests'] as $v)echo '<div class="lead"><b>'.e($v['service']).'</b> · '.e($states[$v['status']]??$v['status']).'<p>'.e($v['date']).' · '.($v['source']==='app'?'Приложение':'Сайт').'</p><p>Желаемое время: '.e($v['requested_date']).' '.e($v['requested_time']).' · '.e($v['master']).'</p></div>';
    echo '</div>';
}
