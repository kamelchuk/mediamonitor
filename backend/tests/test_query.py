from mm.morph import translit, word_forms
from mm.query import build_forms, matches, parse, to_opensearch


def m(query: str, text: str) -> bool:
    q = parse(query)
    return matches(q, text, build_forms(q))


def test_cases_single_word():
    assert m("Кличко", "Зустріч із Віталієм Кличком відбулася")
    assert m("Кличко", "Заява КЛИЧКА щодо укриттів")
    assert m("Укргазбанк", "Укргазбанку дозволили кредит")
    assert not m("Укргазбанк", "ПриватБанк отримав кредит")


def test_name_phrase_any_order_and_cases():
    assert m("Віталій Кличко", "Віталія Кличка викликали до ТСК")
    assert m("Віталій Кличко", "Кличко Віталій прокоментував")
    assert m("Віталій Кличко", "Віталій Володимирович Кличко сказав")
    assert not m("Віталій Кличко", "Віталій Портников написав, а Кличко мовчав увесь день і ніч")


def test_exact_phrase():
    assert m('"Київська міська рада"', "Сьогодні Київська міська рада зібралася")
    assert not m('"Київська міська рада"', "Київської міської ради засідання")


def test_alternatives_and_exclusions():
    assert m("Укргазбанк, Ukrgasbank", "Ukrgasbank issued bonds")
    assert m("Шевченко -Тарас", "Андрій Шевченко забив гол")
    assert not m("Шевченко -Тарас", "Тарас Шевченко народився в 1814")
    assert not m('Шевченко -"Тарас Григорович"', "Тарас Григорович Шевченко")


def test_apostrophe_variants():
    assert m("Мар'їнка", "Бої біля Марʼїнки тривають")


def test_unknown_surname_gets_endings():
    forms = word_forms("Камельчук")
    assert {"камельчука", "камельчуку", "камельчуком"} <= set(forms)
    assert m("Юрій Камельчук", "Юрія Камельчука запросили на ефір")


def test_gender_not_mixed():
    forms = set(word_forms("Зеленський"))
    assert "зеленського" in forms and "зеленська" not in forms


def test_kyiv_does_not_pull_other_lemma():
    assert "кий" not in word_forms("Київ")


def test_translit():
    assert translit("Укргазбанк") == "ukrhazbank"
    assert translit("Згурівка") == "zghurivka"
    assert translit("Юрій") == "yurii"


def test_opensearch_query_shape():
    q = parse("Віталій Кличко, Укргазбанк -бокс")
    body = to_opensearch(q, build_forms(q), {"media"})
    b = body["bool"]
    assert b["minimum_should_match"] == 1
    assert "span_near" in b["should"][0] and "terms" in b["should"][1]
    assert b["must_not"][0]["terms"]["content"][0]
    assert b["filter"] == [{"terms": {"kind": ["media"]}}]


def test_social_search_terms():
    from mm.collector.social import search_terms
    t = search_terms("Укргазбанк, Віталій Кличко, \"Київська рада\" -бокс")
    assert t[0] == "укргазбанк" and "укргазбанку" in t and "укргазбанком" in t
    assert "віталій кличко" in t and '"київська рада"' in t
    assert all("бокс" not in x for x in t)
