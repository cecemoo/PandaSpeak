"""Content for the Treasure Hunt Adventure (student dashboard game).

Six Chinese-themed stops (general Chinese culture). At each stop the player
answers four challenges, collects a virtual cultural treasure with a short
culture note, and earns one clue character. The six clue characters spell
the final phrase that opens the Panda Treasure Chest.

Challenge material is drawn from the site's own Vocabulary / Idiom tables
per level wherever possible (see treasure_hunt_views). The pools below are
the built-in fallback content — in the same shape — for conversation
challenges (the dialogue library carries no Pinyin/BoPoMoFo, so these
mini-dialogues are written for the game) and for levels whose tables are
still thin. Every Chinese string carries BoPoMoFo AND Pinyin, per site
convention. Idiom meanings are always the implied/figurative meaning,
never a word-for-word rendering.
"""


def _v(chars, bopomofo, pinyin, english):
    return {'chars': chars, 'bopomofo': bopomofo, 'pinyin': pinyin, 'english': english}


STOPS = [
    {
        'slug': 'great-wall',
        'icon': '🧱',
        'name': _v('長城', 'ㄔㄤˊ ㄔㄥˊ', 'Chángchéng', 'the Great Wall'),
        'region': 'Northern China',
        'intro': 'Your adventure begins at the Great Wall, winding over '
                 'mountain ridges for thousands of miles. Answer the '
                 'challenges to earn your first treasure.',
        'treasure': {
            'icon': '🪙',
            'name': _v('古代銅錢', 'ㄍㄨˇ ㄉㄞˋ ㄊㄨㄥˊ ㄑㄧㄢˊ', 'gǔdài tóngqián', 'ancient coin'),
            'culture_note': 'For over two thousand years, Chinese coins were '
                            'round with a square hole in the middle. People '
                            'threaded them onto strings to carry them. The '
                            'round shape stood for heaven and the square '
                            'hole for the earth.',
        },
        'clue': _v('學', 'ㄒㄩㄝˊ', 'xué', 'to learn'),
    },
    {
        'slug': 'forbidden-city',
        'icon': '🏯',
        'name': _v('故宮', 'ㄍㄨˋ ㄍㄨㄥ', 'Gùgōng', 'the Forbidden City'),
        'region': 'Beijing',
        'intro': 'Behind the red walls of the Forbidden City, emperors '
                 'lived and worked for almost five hundred years. The '
                 'palace guards will only let you pass if you solve their '
                 'language challenges.',
        'treasure': {
            'icon': '🟢',
            'name': _v('玉佩', 'ㄩˋ ㄆㄟˋ', 'yùpèi', 'jade pendant'),
            'culture_note': 'Jade has been treasured in China for thousands '
                            'of years as a symbol of purity and virtue. '
                            'People wore jade pendants for protection and '
                            'good luck, and an old saying compares a '
                            'gentleman’s character to jade.',
        },
        'clue': _v('中', 'ㄓㄨㄥ', 'zhōng', 'middle'),
    },
    {
        'slug': 'terracotta-army',
        'icon': '🗿',
        'name': _v('兵馬俑', 'ㄅㄧㄥ ㄇㄚˇ ㄩㄥˇ', 'Bīngmǎyǒng', 'the Terracotta Army'),
        'region': "Xi'an",
        'intro': 'Thousands of clay soldiers stand guard in Xi’an, each '
                 'with a different face. They have waited underground for '
                 'more than two thousand years — and they are guarding '
                 'your next treasure.',
        'treasure': {
            'icon': '🏺',
            'name': _v('青花瓷瓶', 'ㄑㄧㄥ ㄏㄨㄚ ㄘˊ ㄆㄧㄥˊ', 'qīnghuācí píng', 'blue-and-white porcelain vase'),
            'culture_note': 'Blue-and-white porcelain is painted with cobalt '
                            'blue under a clear glaze. The town of '
                            'Jingdezhen became famous for it, and these '
                            'vases travelled the world on ships and the '
                            'Silk Road.',
        },
        'clue': _v('文', 'ㄨㄣˊ', 'wén', 'language; writing'),
    },
    {
        'slug': 'guilin',
        'icon': '⛰️',
        'name': _v('桂林山水', 'ㄍㄨㄟˋ ㄌㄧㄣˊ ㄕㄢ ㄕㄨㄟˇ', 'Guìlín shānshuǐ', 'the Guilin landscape'),
        'region': 'Guangxi',
        'intro': 'Green peaks rise straight out of the Li River in '
                 'Guilin, like a painting you can walk into. Cross the '
                 'river by solving the challenges on the way.',
        'treasure': {
            'icon': '🖼️',
            'name': _v('山水畫', 'ㄕㄢ ㄕㄨㄟˇ ㄏㄨㄚˋ', 'shānshuǐhuà', 'landscape painting'),
            'culture_note': 'Chinese landscape painting — mountains and '
                            'water — is one of the oldest art forms in '
                            'China. Artists use brush and ink, and leave '
                            'empty space on purpose, so the viewer can '
                            'feel the quiet harmony between people and '
                            'nature.',
        },
        'clue': _v('很', 'ㄏㄣˇ', 'hěn', 'very'),
    },
    {
        'slug': 'suzhou-gardens',
        'icon': '🌸',
        'name': _v('蘇州園林', 'ㄙㄨ ㄓㄡ ㄩㄢˊ ㄌㄧㄣˊ', 'Sūzhōu yuánlín', 'the Suzhou gardens'),
        'region': 'Jiangsu',
        'intro': 'In Suzhou’s classical gardens, every rock, pond and '
                 'pavilion is placed with care. A scholar’s studio hides '
                 'your next treasure among its scrolls.',
        'treasure': {
            'icon': '📜',
            'name': _v('書法卷軸', 'ㄕㄨ ㄈㄚˇ ㄐㄩㄢˋ ㄓㄡˊ', 'shūfǎ juànzhóu', 'calligraphy scroll'),
            'culture_note': 'Calligraphy — writing Chinese characters with '
                            'a brush — is considered one of the highest '
                            'arts in China. The strength and rhythm of each '
                            'stroke are said to show the writer’s '
                            'character. Scrolls are hung in studies and '
                            'living rooms.',
        },
        'clue': _v('快', 'ㄎㄨㄞˋ', 'kuài', 'fast; happy'),
    },
    {
        'slug': 'temple-of-heaven',
        'icon': '🏮',
        'name': _v('天壇', 'ㄊㄧㄢ ㄊㄢˊ', 'Tiāntán', 'the Temple of Heaven'),
        'region': 'Beijing',
        'intro': 'At the Temple of Heaven, emperors once prayed for good '
                 'harvests under a round blue roof. Solve the final '
                 'challenges to win the Golden Key and open the Panda '
                 'Treasure Chest!',
        'treasure': {
            'icon': '🗝️',
            'name': _v('金鑰匙', 'ㄐㄧㄣ ㄧㄠˋ ㄕ˙', 'jīn yàoshi', 'golden key'),
            'culture_note': 'This golden key is the final treasure of the '
                            'hunt. With all six treasures and all six clue '
                            'characters, you can open the Panda Treasure '
                            'Chest. The Temple of Heaven’s round hall '
                            'stands for heaven, and its blue tiles match '
                            'the colour of the sky.',
        },
        'clue': _v('樂', 'ㄌㄜˋ', 'lè', 'happy'),
    },
]

FINAL_PHRASE = _v('學中文很快樂', 'ㄒㄩㄝˊ ㄓㄨㄥ ㄨㄣˊ ㄏㄣˇ ㄎㄨㄞˋ ㄌㄜˋ',
                  'xué Zhōngwén hěn kuàilè', 'Learning Chinese is a lot of fun!')
CHEST_BONUS = 500


# --------------------------------------------------------------------------
# Fallback vocabulary pools (used when a level's Vocabulary table is thin).
# --------------------------------------------------------------------------
FALLBACK_VOCAB = {
    'level1': [
        _v('你好', 'ㄋㄧˇ ㄏㄠˇ', 'nǐ hǎo', 'hello'),
        _v('謝謝', 'ㄒㄧㄝˋ ㄒㄧㄝ˙', 'xièxie', 'thank you'),
        _v('朋友', 'ㄆㄥˊ ㄧㄡˇ', 'péngyǒu', 'friend'),
        _v('老師', 'ㄌㄠˇ ㄕ', 'lǎoshī', 'teacher'),
        _v('學生', 'ㄒㄩㄝˊ ㄕㄥ˙', 'xuésheng', 'student'),
        _v('水', 'ㄕㄨㄟˇ', 'shuǐ', 'water'),
        _v('茶', 'ㄔㄚˊ', 'chá', 'tea'),
        _v('書', 'ㄕㄨ', 'shū', 'book'),
    ],
    'level2': [
        _v('網路', 'ㄨㄤˇ ㄌㄨˋ', 'wǎnglù', 'internet'),
        _v('手機', 'ㄕㄡˇ ㄐㄧ', 'shǒujī', 'cell phone'),
        _v('電腦', 'ㄉㄧㄢˋ ㄋㄠˇ', 'diànnǎo', 'computer'),
        _v('天氣', 'ㄊㄧㄢ ㄑㄧˋ', 'tiānqì', 'weather'),
        _v('旅行', 'ㄌㄩˇ ㄒㄧㄥˊ', 'lǚxíng', 'to travel'),
        _v('火鍋', 'ㄏㄨㄛˇ ㄍㄨㄛ', 'huǒguō', 'hot pot'),
        _v('醫院', 'ㄧ ㄩㄢˋ', 'yīyuàn', 'hospital'),
        _v('銀行', 'ㄧㄣˊ ㄏㄤˊ', 'yínháng', 'bank'),
    ],
    'level3': [
        _v('經濟', 'ㄐㄧㄥ ㄐㄧˋ', 'jīngjì', 'economy'),
        _v('環境', 'ㄏㄨㄢˊ ㄐㄧㄥˋ', 'huánjìng', 'environment'),
        _v('發展', 'ㄈㄚ ㄓㄢˇ', 'fāzhǎn', 'development; to develop'),
        _v('經驗', 'ㄐㄧㄥ ㄧㄢˋ', 'jīngyàn', 'experience'),
        _v('責任', 'ㄗㄜˊ ㄖㄣˋ', 'zérèn', 'responsibility'),
        _v('社會', 'ㄕㄜˋ ㄏㄨㄟˋ', 'shèhuì', 'society'),
        _v('傳統', 'ㄔㄨㄢˊ ㄊㄨㄥˇ', 'chuántǒng', 'tradition'),
        _v('成功', 'ㄔㄥˊ ㄍㄨㄥ', 'chénggōng', 'success; to succeed'),
    ],
}


# --------------------------------------------------------------------------
# Fallback idiom mysteries. 'meaning' is always the implied meaning.
# --------------------------------------------------------------------------
def _idiom(chars, bopomofo, pinyin, meaning, story):
    return {'chars': chars, 'bopomofo': bopomofo, 'pinyin': pinyin,
            'meaning': meaning, 'story': story}


FALLBACK_IDIOMS = {
    'level1': [
        _idiom('人山人海', 'ㄖㄣˊ ㄕㄢ ㄖㄣˊ ㄏㄞˇ', 'rénshānrénhǎi',
               'a huge crowd of people',
               'On the holiday the park was so full you could hardly move — '
               'people everywhere, like mountains and seas of people.'),
        _idiom('馬馬虎虎', 'ㄇㄚˇ ㄇㄚˇ ㄏㄨ ㄏㄨ˙', 'mǎmǎhūhū',
               'so-so; not too bad, not great',
               'When his friend asked how the exam went, he just shrugged: '
               'not good, not bad — just so-so.'),
        _idiom('一心一意', 'ㄧˋ ㄒㄧㄣ ㄧˊ ㄧˋ', 'yìxīnyíyì',
               'wholeheartedly, with complete focus',
               'She practises calligraphy every morning with her whole '
               'heart, thinking of nothing else.'),
        _idiom('入境隨俗', 'ㄖㄨˋ ㄐㄧㄥˋ ㄙㄨㄟˊ ㄙㄨˊ', 'rùjìngsuísú',
               'when in a new place, follow its customs',
               'When visiting a new country, he always learns the local '
               'greetings and habits first — when in Rome, do as the '
               'Romans do.'),
    ],
    'level2': [
        _idiom('胸有成竹', 'ㄒㄩㄥ ㄧㄡˇ ㄔㄥˊ ㄓㄨˊ', 'xiōngyǒuchéngzhú',
               'having a well-thought-out plan and feeling confident',
               'Before the big exam, Mei smiled calmly. She had reviewed '
               'everything for weeks and already had a complete plan in '
               'mind.'),
        _idiom('畫蛇添足', 'ㄏㄨㄚˋ ㄕㄜˊ ㄊㄧㄢ ㄗㄨˊ', 'huàshétiānzú',
               'ruining something by adding what is not needed',
               'His drawing was already perfect, but he kept adding more '
               'and more details until it looked messy — he spoiled it by '
               'overdoing it.'),
        _idiom('守株待兔', 'ㄕㄡˇ ㄓㄨ ㄉㄞˋ ㄊㄨˋ', 'shǒuzhūdàitù',
               'waiting passively for luck instead of working',
               'After finding one wallet on the street, a man went back to '
               'the same corner every day hoping for another, instead of '
               'looking for a job.'),
        _idiom('半途而廢', 'ㄅㄢˋ ㄊㄨˊ ㄦˊ ㄈㄟˋ', 'bàntú’érfèi',
               'giving up halfway',
               'She started learning the piano with great excitement, but '
               'stopped practising after two months and never finished.'),
    ],
    'level3': [
        _idiom('臥薪嘗膽', 'ㄨㄛˋ ㄒㄧㄣ ㄔㄤˊ ㄉㄢˇ', 'wòxīnchángdǎn',
               'enduring hardship and humiliation to achieve a long-term goal',
               'A defeated king slept on brushwood and tasted bitter gall '
               'every day for years, reminding himself to stay strong '
               'until he could rebuild his kingdom.'),
        _idiom('破釜沉舟', 'ㄆㄛˋ ㄈㄨˇ ㄔㄣˊ ㄓㄡ', 'pòfǔchénzhōu',
               'burning one’s boats — committing fully, with no way back',
               'Before the decisive battle, the general ordered his '
               'soldiers to smash their cooking pots and sink their '
               'boats, so the only choice left was to fight and win.'),
        _idiom('投筆從戎', 'ㄊㄡˊ ㄅㄧˇ ㄘㄨㄥˊ ㄖㄨㄥˊ', 'tóubǐcóngróng',
               'giving up scholarly pursuits to take up a new calling',
               'The young scholar put down his writing brush and joined '
               'the army, trading his books for a soldier’s life.'),
        _idiom('熟能生巧', 'ㄕㄨˊ ㄋㄥˊ ㄕㄥ ㄑㄧㄠˇ', 'shúnéngshēngqiǎo',
               'practice makes perfect',
               'The old oil seller could pour oil through the tiny hole '
               'of a coin without spilling a drop — years of practice '
               'had made his hand perfectly steady.'),
    ],
}


# --------------------------------------------------------------------------
# Conversation challenges, written for the game in the dialogue library's
# shape (the library's own lines carry no Pinyin/BoPoMoFo).
# --------------------------------------------------------------------------
def _line(speaker, chars, bopomofo, pinyin, english):
    return {'speaker': speaker, 'chars': chars, 'bopomofo': bopomofo,
            'pinyin': pinyin, 'english': english}


def _choice(chars, bopomofo, pinyin, english):
    return {'chars': chars, 'bopomofo': bopomofo, 'pinyin': pinyin, 'english': english}


CONVERSATIONS = {
    'level1': [
        {
            'setting': 'Meeting a new friend',
            'lines': [
                _line('A', '你好！你叫什麼名字？', 'ㄋㄧˇ ㄏㄠˇ ㄋㄧˇ ㄐㄧㄠˋ ㄕㄣˊ ㄇㄜ˙ ㄇㄧㄥˊ ㄗ˙',
                      'nǐ hǎo! nǐ jiào shénme míngzi?', 'Hello! What is your name?'),
            ],
            'answer': _choice('我叫小明，你呢？', 'ㄨㄛˇ ㄐㄧㄠˋ ㄒㄧㄠˇ ㄇㄧㄥˊ ㄋㄧˇ ㄋㄜ˙',
                              'wǒ jiào Xiǎomíng, nǐ ne?', 'I’m Xiaoming. And you?'),
            'distractors': [
                _choice('我很好，謝謝。', 'ㄨㄛˇ ㄏㄣˇ ㄏㄠˇ ㄒㄧㄝˋ ㄒㄧㄝ˙',
                        'wǒ hěn hǎo, xièxie', 'I’m very well, thanks.'),
                _choice('我有一本書。', 'ㄨㄛˇ ㄧㄡˇ ㄧˋ ㄅㄣˇ ㄕㄨ',
                        'wǒ yǒu yì běn shū', 'I have a book.'),
                _choice('再見！', 'ㄗㄞˋ ㄐㄧㄢˋ', 'zàijiàn', 'Goodbye!'),
            ],
        },
        {
            'setting': 'Offering a drink',
            'lines': [
                _line('A', '你想喝茶還是水？', 'ㄋㄧˇ ㄒㄧㄤˇ ㄏㄜ ㄔㄚˊ ㄏㄞˊ ㄕˋ ㄕㄨㄟˇ',
                      'nǐ xiǎng hē chá háishì shuǐ?', 'Would you like tea or water?'),
            ],
            'answer': _choice('我想喝茶，謝謝。', 'ㄨㄛˇ ㄒㄧㄤˇ ㄏㄜ ㄔㄚˊ ㄒㄧㄝˋ ㄒㄧㄝ˙',
                              'wǒ xiǎng hē chá, xièxie', 'I’d like tea, thanks.'),
            'distractors': [
                _choice('茶在桌子上。', 'ㄔㄚˊ ㄗㄞˋ ㄓㄨㄛ ㄗ˙ ㄕㄤˋ',
                        'chá zài zhuōzi shàng', 'The tea is on the table.'),
                _choice('今天星期一。', 'ㄐㄧㄣ ㄊㄧㄢ ㄒㄧㄥ ㄑㄧˊ ㄧ',
                        'jīntiān xīngqíyī', 'Today is Monday.'),
                _choice('他是我的老師。', 'ㄊㄚ ㄕˋ ㄨㄛˇ ㄉㄜ˙ ㄌㄠˇ ㄕ',
                        'tā shì wǒ de lǎoshī', 'He is my teacher.'),
            ],
        },
    ],
    'level2': [
        {
            'setting': 'Asking for directions',
            'lines': [
                _line('A', '請問，去醫院怎麼走？', 'ㄑㄧㄥˇ ㄨㄣˋ ㄑㄩˋ ㄧ ㄩㄢˋ ㄗㄣˇ ㄇㄜ˙ ㄗㄡˇ',
                      'qǐngwèn, qù yīyuàn zěnme zǒu?', 'Excuse me, how do I get to the hospital?'),
            ],
            'answer': _choice('一直走，然後右轉就到了。', 'ㄧˋ ㄓˊ ㄗㄡˇ ㄖㄢˊ ㄏㄡˋ ㄧㄡˋ ㄓㄨㄢˇ ㄐㄧㄡˋ ㄉㄠˋ ㄌㄜ˙',
                              'yìzhí zǒu, ránhòu yòuzhuǎn jiù dào le',
                              'Go straight, then turn right and you’ll be there.'),
            'distractors': [
                _choice('醫院很大。', 'ㄧ ㄩㄢˋ ㄏㄣˇ ㄉㄚˋ', 'yīyuàn hěn dà', 'The hospital is big.'),
                _choice('我想去銀行。', 'ㄨㄛˇ ㄒㄧㄤˇ ㄑㄩˋ ㄧㄣˊ ㄏㄤˊ',
                        'wǒ xiǎng qù yínháng', 'I want to go to the bank.'),
                _choice('今天天氣很好。', 'ㄐㄧㄣ ㄊㄧㄢ ㄊㄧㄢ ㄑㄧˋ ㄏㄣˇ ㄏㄠˇ',
                        'jīntiān tiānqì hěn hǎo', 'The weather is nice today.'),
            ],
        },
        {
            'setting': 'Talking about phones',
            'lines': [
                _line('A', '你的手機可以上網嗎？', 'ㄋㄧˇ ㄉㄜ˙ ㄕㄡˇ ㄐㄧ ㄎㄜˇ ㄧˇ ㄕㄤˋ ㄨㄤˇ ㄇㄚ˙',
                      'nǐ de shǒujī kěyǐ shàngwǎng ma?', 'Can your phone connect to the internet?'),
            ],
            'answer': _choice('可以，這裡的網路很快。', 'ㄎㄜˇ ㄧˇ ㄓㄜˋ ㄌㄧˇ ㄉㄜ˙ ㄨㄤˇ ㄌㄨˋ ㄏㄣˇ ㄎㄨㄞˋ',
                              'kěyǐ, zhèlǐ de wǎnglù hěn kuài', 'Yes, the internet here is fast.'),
            'distractors': [
                _choice('我的電腦很舊。', 'ㄨㄛˇ ㄉㄜ˙ ㄉㄧㄢˋ ㄋㄠˇ ㄏㄣˇ ㄐㄧㄡˋ',
                        'wǒ de diànnǎo hěn jiù', 'My computer is old.'),
                _choice('他喜歡旅行。', 'ㄊㄚ ㄒㄧˇ ㄏㄨㄢ ㄌㄩˇ ㄒㄧㄥˊ',
                        'tā xǐhuān lǚxíng', 'He likes travelling.'),
                _choice('火鍋很好吃。', 'ㄏㄨㄛˇ ㄍㄨㄛ ㄏㄣˇ ㄏㄠˇ ㄔ',
                        'huǒguō hěn hǎochī', 'Hot pot is delicious.'),
            ],
        },
    ],
    'level3': [
        {
            'setting': 'Discussing the environment',
            'lines': [
                _line('A', '你覺得保護環境重要嗎？', 'ㄋㄧˇ ㄐㄩㄝˊ ㄉㄜ˙ ㄅㄠˇ ㄏㄨˋ ㄏㄨㄢˊ ㄐㄧㄥˋ ㄓㄨㄥˋ ㄧㄠˋ ㄇㄚ˙',
                      'nǐ juéde bǎohù huánjìng zhòngyào ma?',
                      'Do you think protecting the environment is important?'),
            ],
            'answer': _choice('當然重要，這是我們共同的責任。', 'ㄉㄤ ㄖㄢˊ ㄓㄨㄥˋ ㄧㄠˋ ㄓㄜˋ ㄕˋ ㄨㄛˇ ㄇㄣ˙ ㄍㄨㄥˋ ㄊㄨㄥˊ ㄉㄜ˙ ㄗㄜˊ ㄖㄣˋ',
                              'dāngrán zhòngyào, zhè shì wǒmen gòngtóng de zérèn',
                              'Of course — it is our shared responsibility.'),
            'distractors': [
                _choice('經濟發展很快。', 'ㄐㄧㄥ ㄐㄧˋ ㄈㄚ ㄓㄢˇ ㄏㄣˇ ㄎㄨㄞˋ',
                        'jīngjì fāzhǎn hěn kuài', 'The economy is developing fast.'),
                _choice('他有很多經驗。', 'ㄊㄚ ㄧㄡˇ ㄏㄣˇ ㄉㄨㄛ ㄐㄧㄥ ㄧㄢˋ',
                        'tā yǒu hěn duō jīngyàn', 'He has a lot of experience.'),
                _choice('這是中國的傳統。', 'ㄓㄜˋ ㄕˋ ㄓㄨㄥ ㄍㄨㄛˊ ㄉㄜ˙ ㄔㄨㄢˊ ㄊㄨㄥˇ',
                        'zhè shì Zhōngguó de chuántǒng', 'This is a Chinese tradition.'),
            ],
        },
        {
            'setting': 'Talking about success',
            'lines': [
                _line('A', '你認為成功需要什麼？', 'ㄋㄧˇ ㄖㄣˋ ㄨㄟˊ ㄔㄥˊ ㄍㄨㄥ ㄒㄩ ㄧㄠˋ ㄕㄣˊ ㄇㄜ˙',
                      'nǐ rènwéi chénggōng xūyào shénme?', 'What do you think success requires?'),
            ],
            'answer': _choice('需要努力，也需要耐心。', 'ㄒㄩ ㄧㄠˋ ㄋㄨˇ ㄌㄧˋ ㄧㄝˇ ㄒㄩ ㄧㄠˋ ㄋㄞˋ ㄒㄧㄣ',
                              'xūyào nǔlì, yě xūyào nàixīn', 'It takes hard work, and also patience.'),
            'distractors': [
                _choice('社會變化很大。', 'ㄕㄜˋ ㄏㄨㄟˋ ㄅㄧㄢˋ ㄏㄨㄚˋ ㄏㄣˇ ㄉㄚˋ',
                        'shèhuì biànhuà hěn dà', 'Society changes a lot.'),
                _choice('我喜歡傳統文化。', 'ㄨㄛˇ ㄒㄧˇ ㄏㄨㄢ ㄔㄨㄢˊ ㄊㄨㄥˇ ㄨㄣˊ ㄏㄨㄚˋ',
                        'wǒ xǐhuān chuántǒng wénhuà', 'I like traditional culture.'),
                _choice('他昨天很忙。', 'ㄊㄚ ㄗㄨㄛˊ ㄊㄧㄢ ㄏㄣˇ ㄇㄤˊ',
                        'tā zuótiān hěn máng', 'He was busy yesterday.'),
            ],
        },
    ],
}
