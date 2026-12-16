<?php
declare(strict_types=1);
namespace Myclio\Advertising;
function websiteDemo(): array {
    $rows=static function(array $values): array {
        $out=[];foreach ($values as $name=>$value) $out[]=['dimensions'=>[['name'=>$name]],'metrics'=>[$value]];
        return ['data'=>$out];
    };
    return ['audience'=>['totals'=>[1248,1536,4280,910,142,2.79,24.6]],
    'pages'=>$rows(['Главная'=>1850,'Цены'=>920,'Запись'=>610,'Массаж'=>480,'Солярий'=>420]),
    'sources'=>$rows(['Поиск'=>620,'Реклама'=>540,'Прямые заходы'=>290,'Другие'=>86]),
    'devices'=>$rows(['Смартфоны'=>1198,'Компьютеры'=>302,'Планшеты'=>36]),
    'geography'=>$rows(['Москва'=>1400,'Другие города'=>136]),
    'hours'=>$rows(['10:00'=>120,'12:00'=>180,'18:00'=>230]),
    'actions'=>['Успешная запись'=>['totals'=>[42,40]],'Переход к записи'=>['totals'=>[165,150]],'Нажатие телефона'=>['totals'=>[31,29]]]];
}
