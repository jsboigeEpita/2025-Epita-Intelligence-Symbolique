# Tweety First-Order Logic (FOL) BNF

Source: `org-tweetyproject-logics-fol/src/main/java/org/tweetyproject/logics/fol/parser/FolParser.java`

This document contains the official BNF (Backus-Naur Form) for a first-order logic knowledge base as parsed by the TweetyProject library.

## General Structure

A knowledge base (`KB`) is composed of three parts in a specific order:
1.  Sorts Declarations (`SORTSDEC`)
2.  Declarations (`DECLAR`) for predicates and functors.
3.  Formulas (`FORMULAS`)

```
KB ::= SORTSDEC DECLAR FORMULAS
```

## Syntax Details

### Sorts Declaration (`SORTSDEC`)
Defines sorts and the constants belonging to them.

**BNF:**
```
SORTSDEC ::= ( SORTNAME "=" "{" (CONSTANTNAME ("," CONSTANTNAME)*)? "}" "\n" )*
```
-   **Example:**
    ```
    homme = {socrate}
    planete = {terre, mars, jupiter}
    ```

### Declarations (`DECLAR`)
Defines predicates and functors.

**BNF:**
```
DECLAR     ::== (FUNCTORDEC | PREDDEC)*
PREDDEC    ::== "type" "(" PREDICATENAME ("(" SORTNAME ("," SORTNAME)* ")")? ")" "\n"
FUNCTORDEC ::== "type" "(" SORTNAME "=" FUNCTORNAME "(" (SORTNAME ("," SORTNAME)*)? ")" ")" "\n"
```
-   **Predicate Example:**
    ```
    type(EstMortel(homme))
    type(Influence(ecrivain, culture))
    ```
-   **Functor Example:**
    ```
    type(homme=pere(homme))
    type(homme= mere(homme,homme))
    ```
    **No space around `=`** (measured on the real JVM, #4290): a space is an
    illegal character of the functor definition — `type(homme = pere(homme))`
    is refused with `Illegal characters in functor definition ' pere'`.

**A name in TERM position is read as a functor** (measured on the real JVM,
issue #4290): an application used as the ARGUMENT of another application needs
a functor declaration. A predicate declaration does not serve there
(`Functor 'x' has not been declared`), and the name itself is not the defect
— a capitalised functor name is accepted as such.

### Formulas (`FORMULAS`)
The logical formulas that constitute the knowledge base. They appear after all declarations.

**BNF:**
```
FORMULAS ::= ( "\n" FORMULA)*
FORMULA  ::= ATOM | "forall" VARIABLENAME ":" "(" FORMULA ")" | "exists" VARIABLENAME ":" "(" FORMULA ")" |
             "(" FORMULA ")" | FORMULA "&&" FORMULA | FORMULA "||" FORMULA | "!" FORMULA | "+" | "-" |
             FORMULA "=>" FORMULA | FORMULA "<=>" FORMULA | FORMULA "==" FORMULA | FORMULA "/==" FORMULA |
             FORMULA "^^" FORMULA
ATOM     ::= PREDICATENAME ("(" TERM ("," TERM)* ")")?
TERM     ::= VARIABLENAME | CONSTANTNAME | FUNCTORNAME "(" (TERM ("," TERM)*)?  ")" 
```

- **Example:**
    ```
    EstMortel(socrate)
    forall X:homme (EstMortel(X))